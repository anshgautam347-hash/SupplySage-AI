from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from inventory.models import Product
from suppliers.models import Supplier
from workspaces.services import get_user_workspace

from .models import Alert
from .services import create_alert_with_dedupe


class AlertTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="alert_user", password="StrongPassword!123")
        supplier = Supplier.objects.create(
            name="Alert Vendor", contact_person="V", email="v@example.com",
            phone="4", location="Berlin", average_delivery_time=8, reliability_score=Decimal("80.00"),
        )
        self.product = Product.objects.create(
            name="Control Unit", sku="ALT-01", category="Electronics",
            current_stock=5, reorder_level=20, unit_price=Decimal("30.00"),
            average_daily_demand=Decimal("5.00"), supplier=supplier, supplier_lead_time_days=8,
        )

    def test_alert_deduplication_within_cooldown(self):
        first = create_alert_with_dedupe(
            title="Critical Stock", alert_type=Alert.TYPE_CRITICAL_STOCK,
            severity=Alert.SEVERITY_HIGH, description="Low stock",
            dedupe_key="critical:ALT-01", product=self.product,
        )
        second = create_alert_with_dedupe(
            title="Critical Stock", alert_type=Alert.TYPE_CRITICAL_STOCK,
            severity=Alert.SEVERITY_HIGH, description="Low stock",
            dedupe_key="critical:ALT-01", product=self.product,
        )
        self.assertIsNotNone(first)
        self.assertIsNone(second)
        self.assertEqual(Alert.objects.count(), 1)

    def test_alert_views_render(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("alerts:centre")).status_code, 200)
        self.product.alerts.create(title="Low", alert_type=Alert.TYPE_CRITICAL_STOCK, description="d", workspace=get_user_workspace(self.user))
        self.assertContains(self.client.get(reverse("alerts:centre")), "Low")
