from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse

from suppliers.models import Supplier

from .forms import ProductForm
from .models import InventoryActivity, Product


class InventoryModelValidationTests(TestCase):
    def setUp(self):
        self.supplier = Supplier.objects.create(
            name="Test Supplier",
            contact_person="Jane Doe",
            email="jane@example.com",
            phone="+1-555-0101",
            location="Seattle, USA",
            average_delivery_time=7,
            reliability_score=Decimal("92.00"),
        )

    def test_valid_product_creation_and_sku_normalization(self):
        product = Product.objects.create(
            name="Precision Bolt",
            sku="  bolt-100 ",
            category="Mechanical",
            current_stock=50,
            reorder_level=20,
            unit_price=Decimal("4.50"),
            average_daily_demand=Decimal("5.00"),
            supplier=self.supplier,
            supplier_lead_time_days=7,
        )
        self.assertEqual(product.sku, "BOLT-100")
        self.assertEqual(product.stock_status, "Healthy")
        self.assertEqual(product.stock_value, Decimal("225.00"))

    def test_negative_stock_rejected_by_model_and_form(self):
        product = Product(
            name="Bad Stock Item",
            sku="BAD-1",
            category="Test",
            current_stock=-5,
            reorder_level=10,
            unit_price=Decimal("10.00"),
            average_daily_demand=Decimal("2.00"),
            supplier=self.supplier,
            supplier_lead_time_days=5,
        )
        with self.assertRaises(ValidationError):
            product.full_clean()

        form = ProductForm(
            data={
                "name": "Bad Stock Item",
                "sku": "BAD-2",
                "category": "Test",
                "current_stock": -1,
                "reorder_level": 10,
                "unit_price": "10.00",
                "average_daily_demand": "2.00",
                "supplier": self.supplier.pk,
                "supplier_lead_time_days": 5,
            }
        )
        self.assertFalse(form.is_valid())
        self.assertIn("current_stock", form.errors)

    def test_duplicate_sku_rejected(self):
        Product.objects.create(
            name="Original Item",
            sku="DUP-001",
            category="Electronics",
            current_stock=25,
            reorder_level=10,
            unit_price=Decimal("12.00"),
            average_daily_demand=Decimal("3.00"),
            supplier=self.supplier,
            supplier_lead_time_days=5,
        )
        with self.assertRaises(IntegrityError):
            Product.objects.create(
                name="Duplicate Item",
                sku="DUP-001",
                category="Electronics",
                current_stock=15,
                reorder_level=10,
                unit_price=Decimal("12.00"),
                average_daily_demand=Decimal("3.00"),
                supplier=self.supplier,
                supplier_lead_time_days=5,
            )


class InventoryCRUDViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="analyst", password="StrongTestPassword!99")
        self.supplier = Supplier.objects.create(
            name="CRUD Supplier",
            contact_person="Alex Smith",
            email="alex@example.com",
            phone="+1-555-0202",
            location="Austin, USA",
            average_delivery_time=5,
            reliability_score=Decimal("95.00"),
        )
        self.product = Product.objects.create(
            name="Control Relay",
            sku="REL-101",
            category="Electronics",
            current_stock=40,
            reorder_level=15,
            unit_price=Decimal("18.50"),
            average_daily_demand=Decimal("4.00"),
            supplier=self.supplier,
            supplier_lead_time_days=5,
        )

    def test_protected_management_pages_require_login(self):
        for url in [
            reverse("inventory:create"),
            reverse("inventory:update", args=[self.product.pk]),
            reverse("inventory:delete", args=[self.product.pk]),
        ]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 302)
            self.assertIn(reverse("login"), resp.url)

    def test_authenticated_crud_flow(self):
        self.client.force_login(self.user)

        # Create
        create_resp = self.client.post(
            reverse("inventory:create"),
            data={
                "name": "Voltage Regulator",
                "sku": "REG-202",
                "category": "Electronics",
                "current_stock": 80,
                "reorder_level": 20,
                "unit_price": "9.50",
                "average_daily_demand": "6.00",
                "supplier": self.supplier.pk,
                "supplier_lead_time_days": 5,
            },
        )
        self.assertEqual(create_resp.status_code, 302)
        created = Product.objects.get(sku="REG-202")
        self.assertEqual(InventoryActivity.objects.filter(product=created).count(), 1)

        # List & search filter
        list_resp = self.client.get(reverse("inventory:list"), {"q": "REG-202"})
        self.assertEqual(list_resp.status_code, 200)
        self.assertContains(list_resp, "Voltage Regulator")

        # Update
        update_resp = self.client.post(
            reverse("inventory:update", args=[created.pk]),
            data={
                "name": "Voltage Regulator Pro",
                "sku": "REG-202",
                "category": "Electronics",
                "current_stock": 65,
                "reorder_level": 20,
                "unit_price": "10.00",
                "average_daily_demand": "6.00",
                "supplier": self.supplier.pk,
                "supplier_lead_time_days": 5,
            },
        )
        self.assertEqual(update_resp.status_code, 302)
        created.refresh_from_db()
        self.assertEqual(created.name, "Voltage Regulator Pro")
        self.assertEqual(created.current_stock, 65)

        # Delete
        del_resp = self.client.post(reverse("inventory:delete", args=[created.pk]))
        self.assertEqual(del_resp.status_code, 302)
        self.assertFalse(Product.objects.filter(pk=created.pk).exists())
