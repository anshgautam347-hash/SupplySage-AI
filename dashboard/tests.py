from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from inventory.models import Product
from suppliers.models import Supplier


class DashboardViewTests(TestCase):
    def test_empty_database_dashboard_renders_gracefully(self):
        resp = self.client.get(reverse("dashboard:index"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "No Supply Chain Records Yet")

    def test_populated_dashboard_calculates_real_db_kpis(self):
        supplier = Supplier.objects.create(
            name="Dash Supplier",
            contact_person="Morgan Cole",
            email="morgan@example.com",
            phone="+1-555-0707",
            location="Miami, USA",
            average_delivery_time=8,
            reliability_score=Decimal("89.00"),
        )
        Product.objects.create(
            name="Widget Alpha",
            sku="DASH-01",
            category="Electronics",
            current_stock=15,
            reorder_level=20,
            unit_price=Decimal("10.00"),
            average_daily_demand=Decimal("5.00"),
            supplier=supplier,
            supplier_lead_time_days=8,
        )
        Product.objects.create(
            name="Widget Beta",
            sku="DASH-02",
            category="Packaging",
            current_stock=100,
            reorder_level=20,
            unit_price=Decimal("2.00"),
            average_daily_demand=Decimal("2.00"),
            supplier=supplier,
            supplier_lead_time_days=8,
        )

        resp = self.client.get(reverse("dashboard:index"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["kpis"]["total_products"], 2)
        self.assertEqual(resp.context["kpis"]["total_units"], 115)
        self.assertEqual(resp.context["kpis"]["low_stock_products"], 1)
        self.assertEqual(resp.context["kpis"]["high_risk_products"], 1)
        self.assertEqual(resp.context["kpis"]["total_suppliers"], 1)
        self.assertEqual(resp.context["kpis"]["estimated_inventory_value"], Decimal("350.00"))
