from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from inventory.models import Product
from suppliers.models import Supplier

from .services import assess_all_products, assess_product_risk, generate_recommendations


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
        resp = self.client.get(reverse("risk_management:analysis"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Inventory Risk Detection")
