from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from inventory.models import Product
from suppliers.models import Supplier
from workspaces.services import get_user_workspace

from .financial import analyze_financial_impact
from .services import (
    assess_all_products,
    assess_product_risk,
    generate_enhanced_recommendations,
    generate_recommendations,
)


class RiskDetectionTests(TestCase):
    def setUp(self):
        self.reliable_supplier = Supplier.objects.create(
            name="Reliable Vendor",
            contact_person="Pat Green",
            email="pat@example.com",
            phone="+1-555-0404",
            location="Boston, USA",
            average_delivery_time=10,
            reliability_score=Decimal("95.00"),
        )
        self.watch_supplier = Supplier.objects.create(
            name="Watch Vendor",
            contact_person="Chris Red",
            email="chris@example.com",
            phone="+1-555-0505",
            location="Remote",
            average_delivery_time=10,
            reliability_score=Decimal("72.00"),
        )

    def test_high_risk_classification_when_cover_below_lead_time(self):
        prod = Product.objects.create(
            name="Critical Valve",
            sku="RISK-HIGH",
            category="Mechanical",
            current_stock=20,
            reorder_level=30,
            unit_price=Decimal("50.00"),
            average_daily_demand=Decimal("5.00"),
            supplier=self.reliable_supplier,
            supplier_lead_time_days=10,
        )
        assessment = assess_product_risk(prod)
        self.assertEqual(assessment.risk_level, "High")
        self.assertEqual(assessment.days_of_inventory_remaining, 4.0)
        self.assertTrue(len(assessment.suggested_actions) > 0)

    def test_medium_risk_classification(self):
        prod = Product.objects.create(
            name="Watch Gasket",
            sku="RISK-MED",
            category="Mechanical",
            current_stock=140,
            reorder_level=60,
            unit_price=Decimal("12.00"),
            average_daily_demand=Decimal("10.00"),
            supplier=self.watch_supplier,
            supplier_lead_time_days=10,
        )
        assessment = assess_product_risk(prod)
        self.assertEqual(assessment.risk_level, "Medium")
        self.assertEqual(assessment.days_of_inventory_remaining, 14.0)

    def test_low_risk_and_excess_stock_detection(self):
        prod = Product.objects.create(
            name="Surplus Bracket",
            sku="RISK-LOW",
            category="Mechanical",
            current_stock=500,
            reorder_level=30,
            unit_price=Decimal("5.00"),
            average_daily_demand=Decimal("4.00"),
            supplier=self.reliable_supplier,
            supplier_lead_time_days=5,
        )
        assessment = assess_product_risk(prod)
        self.assertEqual(assessment.risk_level, "Low")
        self.assertTrue(assessment.is_excess_stock)

        recs = generate_recommendations(assess_all_products())
        self.assertTrue(len(recs) >= 1)

    def test_risk_analysis_view(self):
        user = User.objects.create_user(username="risk_view_user", password="StrongPassword!123")
        self.client.force_login(user)
        resp = self.client.get(reverse("risk_management:analysis"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Risk Analysis")
        self.assertContains(resp, "Grouped Recommendations")


class FinancialImpactAndRecommendationsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="fin_user", password="StrongPassword!123")
        self.workspace = get_user_workspace(self.user)
        self.reliable_supplier = Supplier.objects.create(
            workspace=self.workspace,
            name="Fin Reliable Vendor",
            contact_person="Pat Green",
            email="patf@example.com",
            phone="+1-555-0414",
            location="Boston, USA",
            average_delivery_time=7,
            reliability_score=Decimal("95.00"),
        )
        self.unreliable_supplier = Supplier.objects.create(
            workspace=self.workspace,
            name="Fin Watch Vendor",
            contact_person="Chris Red",
            email="chrisf@example.com",
            phone="+1-555-0515",
            location="Remote",
            average_delivery_time=12,
            reliability_score=Decimal("72.00"),
        )

    def test_financial_valuation_excess_and_zero_price_handling(self):
        high_risk_prod = Product.objects.create(
            name="Shortage Pump",
            sku="FIN-HIGH",
            category="Mechanical",
            current_stock=10,
            reorder_level=30,
            unit_price=Decimal("100.00"),
            average_daily_demand=Decimal("5.00"),
            supplier=self.unreliable_supplier,
            supplier_lead_time_days=12,
        )
        excess_prod = Product.objects.create(
            name="Excess Seal",
            sku="FIN-EXCESS",
            category="Mechanical",
            current_stock=500,
            reorder_level=20,
            unit_price=Decimal("10.00"),
            average_daily_demand=Decimal("2.00"),
            supplier=self.reliable_supplier,
            supplier_lead_time_days=7,
        )
        zero_cost_prod = Product.objects.create(
            name="Unpriced Sample",
            sku="FIN-ZERO",
            category="Misc",
            current_stock=40,
            reorder_level=10,
            unit_price=Decimal("0.00"),
            average_daily_demand=Decimal("1.00"),
            supplier=self.reliable_supplier,
            supplier_lead_time_days=7,
        )

        impact = analyze_financial_impact(iterations=50, duration_days=30, random_seed=42)
        # 10*100 + 500*10 + 40*0 = 6000.00
        self.assertEqual(impact.total_inventory_value, 6000.0)
        self.assertEqual(impact.high_risk_inventory_value, 1000.0)
        # Excess on FIN-EXCESS: 500 - (90 * 2) = 320 units * $10 = $3200.00
        self.assertEqual(impact.excess_inventory_value, 3200.0)
        self.assertTrue(any("FIN-ZERO" in note for note in impact.data_quality_notes))
        self.assertEqual(len(impact.scenario_summaries), 3)
        self.assertIn("unmet_demand_acquisition_cost", impact.formulas)

        # Verify unmet demand acquisition cost > 0 on Shortage Pump
        shortage_item = next(p for p in impact.products if p.sku == "FIN-HIGH")
        self.assertGreater(
            shortage_item.scenario_exposures[0]["unmet_demand_acquisition_cost"], 0.0
        )

        # Verify zero cost item stays 0 cleanly
        zero_item = next(p for p in impact.products if p.sku == "FIN-ZERO")
        self.assertEqual(zero_item.total_inventory_value, 0.0)

    def test_empty_portfolio_financial_impact(self):
        impact = analyze_financial_impact(iterations=20, duration_days=14)
        self.assertEqual(impact.product_count, 0)
        self.assertEqual(impact.total_inventory_value, 0.0)
        self.assertEqual(impact.excess_inventory_value, 0.0)

    def test_enhanced_recommendations_include_supporting_metrics(self):
        Product.objects.create(
            name="Urgent Valve",
            sku="REC-01",
            category="Mechanical",
            current_stock=5,
            reorder_level=30,
            unit_price=Decimal("25.00"),
            average_daily_demand=Decimal("6.00"),
            supplier=self.unreliable_supplier,
            supplier_lead_time_days=12,
        )
        Product.objects.create(
            name="Surplus Bolt",
            sku="REC-02",
            category="Mechanical",
            current_stock=600,
            reorder_level=20,
            unit_price=Decimal("2.00"),
            average_daily_demand=Decimal("2.00"),
            supplier=self.reliable_supplier,
            supplier_lead_time_days=7,
        )

        recs = generate_enhanced_recommendations(iterations=50, duration_days=30, random_seed=42)
        action_types = {r.action_type for r in recs}
        self.assertIn("Reorder Now", action_types)
        self.assertIn("Review Supplier Reliability", action_types)
        self.assertIn("Reduce Excess Inventory", action_types)
        for rec in recs:
            self.assertTrue(rec.rationale)
            self.assertIn("mc_stockout_probability", rec.supporting_metrics)

    def test_financial_and_recommendations_api_endpoints(self):
        self.client.force_login(self.user)
        prod = Product.objects.create(
            workspace=self.workspace,
            name="API Item",
            sku="API-01",
            category="Electronics",
            current_stock=12,
            reorder_level=25,
            unit_price=Decimal("30.00"),
            average_daily_demand=Decimal("4.00"),
            supplier=self.unreliable_supplier,
            supplier_lead_time_days=10,
        )

        fin_resp = self.client.get(reverse("api-financial-impact"))
        self.assertEqual(fin_resp.status_code, 200)
        fin_data = fin_resp.json()
        self.assertEqual(fin_data["total_inventory_value"], 360.0)
        self.assertIn("formulas", fin_data)

        fin_prod_resp = self.client.get(
            reverse("api-financial-impact-product", args=[prod.pk])
        )
        self.assertEqual(fin_prod_resp.status_code, 200)
        self.assertEqual(fin_prod_resp.json()["product_count"], 1)

        bad_fin_resp = self.client.get(reverse("api-financial-impact"), {"iterations": 2})
        self.assertEqual(bad_fin_resp.status_code, 400)

        rec_resp = self.client.get(reverse("api-risk-recommendations"))
        self.assertEqual(rec_resp.status_code, 200)
        rec_data = rec_resp.json()
        self.assertGreaterEqual(rec_data["count"], 1)
        self.assertIn("supporting_metrics", rec_data["recommendations"][0])
