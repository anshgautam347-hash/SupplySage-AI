import os
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from inventory.models import Product
from suppliers.models import Supplier

from .models import Alert, NotificationPreference, WhatsAppMessageLog
from .services import create_alert_with_dedupe, send_whatsapp_alert


class AlertsAndWhatsAppTests(TestCase):
    def setUp(self):
        # Hide real Twilio keys from .env so tests can never contact Twilio.
        blank = {"TWILIO_ACCOUNT_SID": "", "TWILIO_AUTH_TOKEN": "", "TWILIO_WHATSAPP_FROM": ""}
        env = patch.dict(os.environ, blank)
        env.start()
        self.addCleanup(env.stop)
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

    def test_whatsapp_skips_without_opt_in_and_uses_test_mode_without_creds(self):
        alert = create_alert_with_dedupe(
            title="Delayed Shipment", alert_type=Alert.TYPE_SHIPMENT_DELAY,
            severity=Alert.SEVERITY_HIGH, description="Delay", dedupe_key="ship:1",
        )
        skipped_log = send_whatsapp_alert(alert, self.user)
        self.assertEqual(skipped_log.status, WhatsAppMessageLog.STATUS_SKIPPED)

        NotificationPreference.objects.create(
            user=self.user, whatsapp_phone="+14155550199", whatsapp_opt_in=True
        )
        test_log = send_whatsapp_alert(alert, self.user)
        self.assertEqual(test_log.status, WhatsAppMessageLog.STATUS_TEST_MODE)

    def test_alert_views_render(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("alerts:centre")).status_code, 200)
        self.assertEqual(self.client.get(reverse("alerts:preferences")).status_code, 200)
