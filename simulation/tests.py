from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from forecasting.models import DemandRecord
from inventory.models import Product
from suppliers.models import Supplier
from workspaces.services import get_user_workspace

from .monte_carlo import (
    MonteCarloInput,
    run_monte_carlo_simulation,
    validate_monte_carlo_params,
)
from .services import SimulationInput, run_product_simulation
from .strategy import compare_inventory_strategies


class ScenarioSimulationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="scen_user", password="StrongPassword!123")
        self.workspace = get_user_workspace(self.user)
        self.supplier = Supplier.objects.create(
            workspace=self.workspace,
            name="Sim Supplier",
            contact_person="Taylor Ray",
            email="taylor@example.com",
            phone="+1-555-0606",
            location="Portland, USA",
            average_delivery_time=7,
            reliability_score=Decimal("90.00"),
        )
        self.product = Product.objects.create(
            workspace=self.workspace,
            name="Power Module",
            sku="SIM-01",
            category="Electronics",
            current_stock=100,
            reorder_level=40,
            unit_price=Decimal("45.00"),
            average_daily_demand=Decimal("10.00"),
            supplier=self.supplier,
            supplier_lead_time_days=7,
        )

    def test_disrupted_scenario_increases_demand_and_unmet_shortfall(self):
        sim_input = SimulationInput(
            demand_increase_pct=50.0,
            supplier_delay_days=10,
            duration_days=30,
        )
        comparison = run_product_simulation(self.product, sim_input)

        self.assertEqual(comparison.baseline.projected_demand, 300.0)
        self.assertEqual(comparison.scenario.projected_demand, 450.0)
        self.assertTrue(comparison.scenario.stockout_occurred)
        self.assertGreater(comparison.scenario.unmet_demand, comparison.baseline.unmet_demand)
        self.assertEqual(len(comparison.scenario.daily_stock_series), 30)

    def test_simulator_view_renders(self):
        self.client.force_login(self.user)
        resp = self.client.get(
            reverse("simulation:simulator"),
            {
                "product": self.product.pk,
                "demand_increase_pct": 25,
                "supplier_delay_days": 5,
                "duration_days": 30,
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Power Module")
        self.assertContains(resp, "Simulation Assumptions")


class MonteCarloSimulationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="simuser", password="StrongPassword!123")
        self.workspace = get_user_workspace(self.user)
        self.supplier = Supplier.objects.create(
            workspace=self.workspace,
            name="MC Supplier",
            contact_person="Jordan Lee",
            email="jordan@example.com",
            phone="+1-555-0808",
            location="Seattle, USA",
            average_delivery_time=7,
            reliability_score=Decimal("82.00"),
        )
        self.product = Product.objects.create(
            workspace=self.workspace,
            name="Industrial Controller",
            sku="MC-100",
            category="Electronics",
            current_stock=90,
            reorder_level=35,
            unit_price=Decimal("40.00"),
            average_daily_demand=Decimal("10.00"),
            supplier=self.supplier,
            supplier_lead_time_days=7,
        )

    def test_reproducibility_with_fixed_random_seed(self):
        params = MonteCarloInput(
            demand_increase_pct=20.0,
            supplier_delay_days=4,
            duration_days=30,
            iterations=200,
            random_seed=12345,
        )
        res_a = run_monte_carlo_simulation(self.product, params)
        res_b = run_monte_carlo_simulation(self.product, params)

        self.assertEqual(res_a.stockout_probability, res_b.stockout_probability)
        self.assertEqual(res_a.average_unmet_demand, res_b.average_unmet_demand)
        self.assertEqual(res_a.average_remaining_inventory, res_b.average_remaining_inventory)
        self.assertEqual(res_a.percentiles, res_b.percentiles)
        self.assertEqual(res_a.service_level, res_b.service_level)
        self.assertEqual(res_a.minimum_inventory, res_b.minimum_inventory)
        self.assertIsNotNone(res_a.p90_outcome)
        self.assertIsNotNone(res_a.p95_outcome)
        self.assertTrue(res_a.uses_fallback_assumptions)

    def test_historical_demand_variability_used_when_available(self):
        start = date(2026, 11, 1)
        for idx, val in enumerate([8, 12, 15, 7, 11, 14, 9, 13, 10, 12]):
            DemandRecord.objects.create(
                product=self.product,
                date=start + timedelta(days=idx),
                units_demanded=val,
            )

        res = run_monte_carlo_simulation(
            self.product,
            MonteCarloInput(iterations=150, duration_days=30, random_seed=42),
        )
        self.assertEqual(res.demand_info.source, "historical_demand_records")
        self.assertEqual(res.demand_info.historical_record_count, 10)
        self.assertGreater(res.demand_info.base_daily_std, 0.0)
        self.assertGreater(res.expected_inventory_consumption, 0.0)
        self.assertIn("p50", res.percentiles)
        self.assertIn("p95", res.percentiles)

    def test_supplier_delay_increases_stockout_probability_and_unmet_demand(self):
        base = run_monte_carlo_simulation(
            self.product,
            MonteCarloInput(supplier_delay_days=0, duration_days=30, iterations=300, random_seed=7),
        )
        delayed = run_monte_carlo_simulation(
            self.product,
            MonteCarloInput(supplier_delay_days=15, duration_days=30, iterations=300, random_seed=7),
        )
        self.assertGreaterEqual(delayed.stockout_probability, base.stockout_probability)
        self.assertGreater(delayed.average_unmet_demand, base.average_unmet_demand)
        self.assertGreater(
            delayed.estimated_financial_exposure["average_unmet_demand_cost"],
            base.estimated_financial_exposure["average_unmet_demand_cost"],
        )

    def test_zero_inventory_and_zero_demand_edge_cases(self):
        zero_stock_prod = Product.objects.create(
            name="Empty Bin",
            sku="MC-ZERO-STK",
            category="Parts",
            current_stock=0,
            reorder_level=20,
            unit_price=Decimal("15.00"),
            average_daily_demand=Decimal("5.00"),
            supplier=self.supplier,
            supplier_lead_time_days=7,
        )
        res_empty = run_monte_carlo_simulation(
            zero_stock_prod,
            MonteCarloInput(iterations=50, duration_days=14, random_seed=11),
        )
        self.assertEqual(res_empty.stockout_probability, 1.0)
        self.assertGreater(res_empty.average_unmet_demand, 0.0)

        zero_demand_prod = Product.objects.create(
            name="Idle Spare",
            sku="MC-ZERO-DEM",
            category="Parts",
            current_stock=50,
            reorder_level=10,
            unit_price=Decimal("25.00"),
            average_daily_demand=Decimal("0.00"),
            supplier=self.supplier,
            supplier_lead_time_days=7,
        )
        res_idle = run_monte_carlo_simulation(
            zero_demand_prod,
            MonteCarloInput(iterations=50, duration_days=20, random_seed=11),
        )
        self.assertEqual(res_idle.stockout_probability, 0.0)
        self.assertEqual(res_idle.average_unmet_demand, 0.0)
        self.assertEqual(res_idle.average_remaining_inventory, 50.0)

    def test_input_boundary_validation(self):
        with self.assertRaises(ValueError):
            validate_monte_carlo_params(demand_increase_pct=-85.0)
        with self.assertRaises(ValueError):
            validate_monte_carlo_params(demand_increase_pct=550.0)
        with self.assertRaises(ValueError):
            validate_monte_carlo_params(supplier_delay_days=200)
        with self.assertRaises(ValueError):
            validate_monte_carlo_params(duration_days=0)
        with self.assertRaises(ValueError):
            validate_monte_carlo_params(iterations=5)

    def test_monte_carlo_and_strategy_api_endpoints(self):
        mc_url = reverse("api-simulation-monte-carlo")
        strat_url = reverse("api-simulation-strategy-comparison")

        # Unauthenticated POST should be rejected (403)
        unauth_resp = self.client.post(
            mc_url,
            data={"product_id": self.product.pk},
            content_type="application/json",
        )
        self.assertEqual(unauth_resp.status_code, 403)

        self.client.force_login(self.user)

        # Invalid parameters -> 400
        bad_resp = self.client.post(
            mc_url,
            data={"product_id": self.product.pk, "demand_increase_pct": 999},
            content_type="application/json",
        )
        self.assertEqual(bad_resp.status_code, 400)

        # Missing product -> 404
        missing_resp = self.client.post(
            mc_url,
            data={"product_id": 999999},
            content_type="application/json",
        )
        self.assertEqual(missing_resp.status_code, 404)

        # Valid Monte Carlo request -> 200
        ok_resp = self.client.post(
            mc_url,
            data={
                "product_id": self.product.pk,
                "demand_increase_pct": 25,
                "supplier_delay_days": 5,
                "duration_days": 30,
                "iterations": 100,
                "random_seed": 42,
            },
            content_type="application/json",
        )
        self.assertEqual(ok_resp.status_code, 200)
        payload = ok_resp.json()
        self.assertIn("stockout_probability", payload)
        self.assertIn("percentiles", payload)
        self.assertIn("estimated_financial_exposure", payload)

        # Valid Strategy Comparison request -> 200
        strat_resp = self.client.post(
            strat_url,
            data={
                "product_id": self.product.pk,
                "demand_increase_pct": 20,
                "supplier_delay_days": 5,
                "duration_days": 30,
                "iterations": 100,
                "random_seed": 42,
            },
            content_type="application/json",
        )
        self.assertEqual(strat_resp.status_code, 200)
        strat_data = strat_resp.json()
        self.assertIn("traditional", strat_data)
        self.assertIn("supplysage", strat_data)
        self.assertIn("comparison_deltas", strat_data)


class StrategyComparisonTests(TestCase):
    def setUp(self):
        self.supplier = Supplier.objects.create(
            name="Strat Vendor",
            contact_person="Morgan Reed",
            email="morgan@example.com",
            phone="+1-555-0909",
            location="Chicago, USA",
            average_delivery_time=10,
            reliability_score=Decimal("76.00"),
        )
        self.product = Product.objects.create(
            name="Servo Valve",
            sku="STRAT-01",
            category="Mechanical",
            current_stock=65,
            reorder_level=25,
            unit_price=Decimal("50.00"),
            average_daily_demand=Decimal("8.00"),
            supplier=self.supplier,
            supplier_lead_time_days=10,
        )
        start = date(2026, 10, 15)
        for idx in range(20):
            DemandRecord.objects.create(
                product=self.product,
                date=start + timedelta(days=idx),
                units_demanded=7 + (idx % 4),
            )

    def test_fair_comparison_uses_identical_inputs_and_real_calculations(self):
        params = MonteCarloInput(
            demand_increase_pct=25.0,
            supplier_delay_days=4,
            duration_days=30,
            iterations=200,
            random_seed=99,
        )
        comp = compare_inventory_strategies(self.product, params)

        self.assertEqual(comp.seed_used, 99)
        self.assertEqual(comp.inputs, params)
        self.assertTrue(len(comp.shared_conditions) >= 4)

        for side in (comp.traditional, comp.supplysage):
            self.assertGreaterEqual(side.stockout_probability, 0.0)
            self.assertLessEqual(side.stockout_probability, 1.0)
            self.assertGreaterEqual(side.inventory_utilization, 0.0)
            self.assertLessEqual(side.inventory_utilization, 1.0001)
            self.assertIn("unmet_demand_acquisition_cost", side.financial_exposure)
            self.assertIn("excess_inventory_value", side.financial_exposure)

        # Verify comparison deltas match computed difference rather than hardcoded constants
        expected_prob_delta = round(
            comp.supplysage.stockout_probability - comp.traditional.stockout_probability, 4
        )
        self.assertEqual(
            comp.comparison_deltas["stockout_probability_delta"], expected_prob_delta
        )
        self.assertIn("why_they_differ", comp.explanation)
        self.assertIn("better_strategy_for_scenario", comp.explanation)
        self.assertIn("trade_offs", comp.explanation)
        self.assertIn("confidence_note", comp.explanation)
        self.assertIn("estimated_holding_cost", comp.traditional.financial_exposure)
        self.assertIn("estimated_holding_cost", comp.supplysage.financial_exposure)
        self.assertGreaterEqual(comp.traditional.service_level, 0.0)
        self.assertLessEqual(comp.supplysage.service_level, 1.0)

    def test_pending_po_and_empirical_supplier_delivery_records_used(self):
        from django.utils import timezone
        from procurement.services import approve_purchase_order, create_purchase_order
        from suppliers.models import SupplierDeliveryRecord

        today = timezone.localdate()
        for offset in range(3):
            SupplierDeliveryRecord.objects.create(
                supplier=self.supplier,
                product_sku=self.product.sku,
                ordered_quantity=50,
                received_quantity=50,
                promised_delivery_date=today - timedelta(days=10 + offset),
                actual_delivery_date=today - timedelta(days=8 + offset),  # +2d late
                delivery_status=SupplierDeliveryRecord.STATUS_LATE,
            )

        user = User.objects.create_user(username="po_sim_u", password="StrongPassword!123")
        po = create_purchase_order(
            product=self.product,
            supplier=self.supplier,
            ordered_quantity=120,
            expected_delivery_date=today + timedelta(days=3),
            created_by=user,
        )
        approve_purchase_order(po, user)

        res = run_monte_carlo_simulation(
            self.product,
            MonteCarloInput(iterations=50, duration_days=30, random_seed=42),
        )
        self.assertFalse(res.delay_info.is_fallback)
        self.assertIn("Measured from 3 historical delivery record(s)", res.delay_info.note)
