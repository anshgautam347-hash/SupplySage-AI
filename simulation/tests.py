from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from inventory.models import Product
from suppliers.models import Supplier

from .services import SimulationInput, run_product_simulation


class ScenarioSimulationTests(TestCase):
    def setUp(self):
        self.supplier = Supplier.objects.create(
            name="Sim Supplier",
            contact_person="Taylor Ray",
            email="taylor@example.com",
            phone="+1-555-0606",
            location="Portland, USA",
            average_delivery_time=7,
            reliability_score=Decimal("90.00"),
        )
        self.product = Product.objects.create(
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
        self.assertContains(resp, "Visible Simulation Assumptions")
