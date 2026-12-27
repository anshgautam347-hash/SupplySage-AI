from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from inventory.models import Product
from procurement.services import create_purchase_order
from suppliers.models import Supplier
from workspaces.services import get_user_workspace

from .models import Shipment
from .services import analyze_shipment_delay_impact, plan_route_options


class LogisticsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="logi_user", password="StrongPassword!123")
        self.workspace = get_user_workspace(self.user)
        supplier = Supplier.objects.create(
            workspace=self.workspace,
            name="Logi Supplier", contact_person="L", email="l@example.com",
            phone="3", location="Osaka", average_delivery_time=10, reliability_score=Decimal("85.00"),
        )
        self.product = Product.objects.create(
            workspace=self.workspace,
            name="Valve Assembly", sku="LOGI-01", category="Parts",
            current_stock=15, reorder_level=30, unit_price=Decimal("50.00"),
            average_daily_demand=Decimal("5.00"), supplier=supplier, supplier_lead_time_days=10,
        )
        self.po = create_purchase_order(product=self.product, supplier=supplier, ordered_quantity=100)
        self.shipment = Shipment.objects.create(
            workspace=self.workspace,
            reference="SHP-TEST-01",
            purchase_order=self.po,
            supplier=supplier,
            origin="Osaka",
            destination="Primary Warehouse",
            expected_arrival_date=timezone.localdate() + timedelta(days=10),
            status=Shipment.STATUS_DELAYED,
            delay_days=4,
        )

    def test_delay_impact_detects_shortage_risk(self):
        impact = analyze_shipment_delay_impact(self.shipment)
        self.assertTrue(impact.causes_stockout_risk)
        self.assertGreater(impact.estimated_shortage_units, 0)

    def test_route_options_labelled_fallback(self):
        routes = plan_route_options("Osaka", "Chicago")
        self.assertEqual(len(routes), 3)
        self.assertTrue(all("Fallback" in r.assumptions for r in routes))

    def test_logistics_views_render(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("logistics:list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("logistics:detail", args=[self.shipment.pk])).status_code, 200)
