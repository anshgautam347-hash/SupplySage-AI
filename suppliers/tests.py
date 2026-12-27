from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from inventory.models import Product
from workspaces.services import get_user_workspace

from .models import Supplier


class SupplierCRUDTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="ops", password="StrongTestPassword!99")
        self.workspace = get_user_workspace(self.user)
        self.supplier = Supplier.objects.create(
            workspace=self.workspace,
            name="Nordic Parts",
            contact_person="Erik Holm",
            email="erik@nordic.example",
            phone="+46-8-555-0100",
            location="Stockholm, Sweden",
            average_delivery_time=10,
            reliability_score=Decimal("91.00"),
        )

    def test_supplier_list_and_create(self):
        self.client.force_login(self.user)
        resp = self.client.get(reverse("suppliers:list"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Nordic Parts")

        create_resp = self.client.post(
            reverse("suppliers:create"),
            data={
                "name": "Pacific Freight",
                "contact_person": "Mei Lin",
                "email": "mei@pacific.example",
                "phone": "+1-555-0199",
                "location": "San Jose, USA",
                "average_delivery_time": 6,
                "reliability_score": "94.50",
            },
        )
        self.assertEqual(create_resp.status_code, 302)
        self.assertTrue(Supplier.objects.filter(name="Pacific Freight").exists())

    def test_protected_error_when_deleting_supplier_with_products(self):
        Product.objects.create(
            workspace=self.workspace,
            name="Linked Widget",
            sku="LNK-01",
            category="Parts",
            current_stock=20,
            reorder_level=5,
            unit_price=Decimal("10.00"),
            average_daily_demand=Decimal("2.00"),
            supplier=self.supplier,
            supplier_lead_time_days=10,
        )
        self.client.force_login(self.user)
        resp = self.client.post(reverse("suppliers:delete", args=[self.supplier.pk]))
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(Supplier.objects.filter(pk=self.supplier.pk).exists())
