from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from alerts.models import Alert
from inventory.models import Product
from logistics.models import Shipment
from procurement.models import PurchaseOrder
from procurement.services import create_purchase_order
from suppliers.models import Supplier

from .models import Workspace
from .services import get_user_workspace


class WorkspaceAuthAndIsolationTests(TestCase):
    def setUp(self):
        self.user_a = User.objects.create_user(username="alice", password="StrongPassword!123")
        self.user_b = User.objects.create_user(username="bob", password="StrongPassword!123")
        self.ws_a = get_user_workspace(self.user_a)
        self.ws_b = get_user_workspace(self.user_b)

        self.sup_a = Supplier.objects.create(
            workspace=self.ws_a,
            name="Alice Vendor",
            contact_person="A",
            email="a@example.com",
            phone="1",
            location="Chicago",
            average_delivery_time=7,
            reliability_score=Decimal("92.00"),
        )
        self.sup_b = Supplier.objects.create(
            workspace=self.ws_b,
            name="Bob Vendor",
            contact_person="B",
            email="b@example.com",
            phone="2",
            location="Dallas",
            average_delivery_time=5,
            reliability_score=Decimal("90.00"),
        )

        self.prod_a = Product.objects.create(
            workspace=self.ws_a,
            name="Alice Sensor",
            sku="ALC-001",
            category="Electronics",
            current_stock=15,
            reorder_level=30,
            unit_price=Decimal("40.00"),
            average_daily_demand=Decimal("5.00"),
            supplier=self.sup_a,
            supplier_lead_time_days=7,
        )
        self.prod_b = Product.objects.create(
            workspace=self.ws_b,
            name="Bob Valve",
            sku="BOB-001",
            category="Parts",
            current_stock=50,
            reorder_level=10,
            unit_price=Decimal("25.00"),
            average_daily_demand=Decimal("2.00"),
            supplier=self.sup_b,
            supplier_lead_time_days=5,
        )

        self.po_b = create_purchase_order(
            product=self.prod_b, supplier=self.sup_b, ordered_quantity=40, created_by=self.user_b
        )
        self.ship_b = Shipment.objects.create(
            workspace=self.ws_b,
            reference="SHP-BOB-1",
            purchase_order=self.po_b,
            supplier=self.sup_b,
            origin="Dallas",
            destination="Bob Hub",
            expected_arrival_date="2026-12-30",
        )
        self.alert_b = Alert.objects.create(
            workspace=self.ws_b,
            title="Bob Alert",
            alert_type=Alert.TYPE_CRITICAL_STOCK,
            severity=Alert.SEVERITY_HIGH,
            description="Private alert",
            product=self.prod_b,
        )

    def test_public_pages_accessible_and_business_pages_require_auth(self):
        # Anonymous user sees landing page on /
        resp = self.client.get(reverse("dashboard:index"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Know when stock runs out")

        # Public auth pages work
        self.assertEqual(self.client.get(reverse("login")).status_code, 200)
        self.assertEqual(self.client.get(reverse("dashboard:register")).status_code, 200)
        self.assertEqual(self.client.get(reverse("password_reset")).status_code, 200)

        # Business views redirect anonymous users to login
        protected_urls = [
            reverse("inventory:list"),
            reverse("suppliers:list"),
            reverse("forecasting:overview"),
            reverse("risk_management:analysis"),
            reverse("simulation:simulator"),
            reverse("procurement:list"),
            reverse("logistics:list"),
            reverse("alerts:centre"),
            reverse("dashboard:reports"),
            reverse("ai_copilot:index"),
            reverse("workspaces:profile"),
        ]
        for url in protected_urls:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 302, f"Expected redirect for {url}")
            self.assertIn("/accounts/login/", r.url)

        # Business APIs reject anonymous users (403)
        api_urls = [
            "/api/v1/products/",
            "/api/v1/suppliers/",
            "/api/v1/purchase-orders/",
            "/api/v1/shipments/",
            "/api/v1/alerts/",
            "/api/v1/risk/",
            "/api/v1/financial-impact/",
            f"/api/v1/forecasting/{self.prod_a.pk}/",
        ]
        for url in api_urls:
            r = self.client.get(url)
            self.assertEqual(r.status_code, 403, f"Expected 403 for {url}")

    def test_same_sku_allowed_across_different_workspaces(self):
        dup_for_bob = Product.objects.create(
            workspace=self.ws_b,
            name="Bob Copy SKU",
            sku="ALC-001",
            category="Electronics",
            current_stock=10,
            reorder_level=5,
            unit_price=Decimal("10.00"),
            average_daily_demand=Decimal("1.00"),
            supplier=self.sup_b,
            supplier_lead_time_days=5,
        )
        self.assertEqual(dup_for_bob.sku, "ALC-001")

    def test_cross_user_html_url_isolation(self):
        self.client.force_login(self.user_a)

        # Alice cannot view, edit, or delete Bob's product, supplier, PO, shipment, or alert
        self.assertEqual(self.client.get(reverse("inventory:detail", args=[self.prod_b.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("inventory:update", args=[self.prod_b.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("inventory:delete", args=[self.prod_b.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("suppliers:detail", args=[self.sup_b.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("procurement:detail", args=[self.po_b.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("logistics:detail", args=[self.ship_b.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("alerts:acknowledge", args=[self.alert_b.pk])).status_code, 404)

        # Dashboard only shows Alice's 1 product and 1 supplier
        dash = self.client.get(reverse("dashboard:index"))
        self.assertEqual(dash.context["kpis"]["total_products"], 1)
        self.assertEqual(dash.context["kpis"]["total_suppliers"], 1)

    def test_cross_user_api_isolation_and_fk_validation(self):
        self.client.force_login(self.user_a)

        # List APIs only return Alice's objects
        prod_list = self.client.get("/api/v1/products/").json()
        self.assertEqual(prod_list["count"], 1)
        self.assertEqual(prod_list["results"][0]["sku"], "ALC-001")

        # Direct detail / forecasting / simulation / financial requests against Bob's IDs return 404
        self.assertEqual(self.client.get(f"/api/v1/products/{self.prod_b.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/suppliers/{self.sup_b.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/forecasting/{self.prod_b.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/financial-impact/{self.prod_b.pk}/").status_code, 404)
        self.assertEqual(
            self.client.post(
                "/api/v1/simulation/monte-carlo/",
                data={"product_id": self.prod_b.pk},
                content_type="application/json",
            ).status_code,
            404,
        )

        # Alice cannot create a product referencing Bob's supplier ID
        bad_fk = self.client.post(
            "/api/v1/products/",
            data={
                "name": "Hijack Attempt",
                "sku": "HIJ-01",
                "category": "Parts",
                "current_stock": 10,
                "reorder_level": 5,
                "unit_price": "10.00",
                "average_daily_demand": "1.00",
                "supplier": self.sup_b.pk,
                "supplier_lead_time_days": 5,
            },
            content_type="application/json",
        )
        self.assertEqual(bad_fk.status_code, 400)

    @patch("ai_copilot.orchestrator.ask_gemini", return_value='{"intent": "explain_risk", "product": "BOB-001"}')
    def test_copilot_cannot_resolve_other_users_product(self, _mock):
        self.client.force_login(self.user_a)
        resp = self.client.post(
            reverse("ai_copilot:ask"),
            data='{"question": "Explain risk for BOB-001"}',
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn('find "BOB-001" in your inventory', resp.json()["error"])
        self.assertFalse([label for label in resp.json()["labels"] if "BOB" in label])

    def test_profile_and_workspace_settings_update(self):
        self.client.force_login(self.user_a)
        resp = self.client.post(
            reverse("workspaces:profile"),
            data={
                "first_name": "Alice",
                "last_name": "Smith",
                "email": "alice@company.example",
                "job_title": "VP Supply Chain",
                "phone": "+1-555-0100",
                "workspace_name": "Alice Ops",
                "company_name": "Alice Logistics Inc.",
                "currency": "USD",
            },
        )
        self.assertEqual(resp.status_code, 302)
        ws = Workspace.objects.get(pk=self.ws_a.pk)
        self.assertEqual(ws.name, "Alice Ops")
        self.assertEqual(ws.company_name, "Alice Logistics Inc.")
