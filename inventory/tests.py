from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse

from suppliers.models import Supplier
from workspaces.services import get_user_workspace

from .forms import ProductForm
from .importers import (
    build_template_csv,
    build_template_xlsx,
    commit_inventory_import,
    parse_and_validate_bytes,
    seed_sample_workspace_data,
)
from .models import InventoryActivity, InventoryImportJob, InventoryMovement, Product


class InventoryModelValidationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="inv_model", password="StrongPassword!123")
        self.workspace = get_user_workspace(self.user)
        self.supplier = Supplier.objects.create(
            workspace=self.workspace,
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
            workspace=self.workspace,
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
                workspace=self.workspace,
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
        self.workspace = get_user_workspace(self.user)
        self.supplier = Supplier.objects.create(
            workspace=self.workspace,
            name="CRUD Supplier",
            contact_person="Alex Smith",
            email="alex@example.com",
            phone="+1-555-0202",
            location="Austin, USA",
            average_delivery_time=5,
            reliability_score=Decimal("95.00"),
        )
        self.product = Product.objects.create(
            workspace=self.workspace,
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
                "supplier_name": self.supplier.name,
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
                "supplier_name": self.supplier.name,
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


class InventoryImportOnboardingAndStockOpsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="ops_mgr", password="StrongPassword!123")
        self.workspace = get_user_workspace(self.user)
        self.supplier = Supplier.objects.create(
            workspace=self.workspace,
            name="Acme Components",
            contact_person="Jane",
            email="jane@acme.example",
            phone="123",
            location="Chicago",
            average_delivery_time=7,
            reliability_score=Decimal("93.00"),
        )
        self.product = Product.objects.create(
            workspace=self.workspace,
            name="Existing Pump",
            sku="PUMP-01",
            category="Mechanical",
            current_stock=30,
            reorder_level=10,
            unit_price=Decimal("50.00"),
            average_daily_demand=Decimal("3.00"),
            supplier=self.supplier,
            supplier_lead_time_days=7,
        )

    def test_stock_in_out_reserve_release_and_negative_guard(self):
        self.client.force_login(self.user)
        url = reverse("inventory:stock_operation", args=[self.product.pk])

        # Stock-in +20 -> 50
        self.client.post(url, {"operation": "stock_in", "quantity": 20, "reason": "Restock"})
        self.product.refresh_from_db()
        self.assertEqual(self.product.current_stock, 50)

        # Reserve 15 -> available 35
        self.client.post(url, {"operation": "reserve", "quantity": 15, "reason": "Order #1"})
        self.product.refresh_from_db()
        self.assertEqual(self.product.reserved_stock, 15)
        self.assertEqual(self.product.available_stock, 35)

        # Cannot stock-out 40 when only 35 unreserved available
        self.client.post(url, {"operation": "stock_out", "quantity": 40, "reason": "Over-issue"})
        self.product.refresh_from_db()
        self.assertEqual(self.product.current_stock, 50)

        # Release 15, then stock-out 10 -> 40
        self.client.post(url, {"operation": "release", "quantity": 15})
        self.client.post(url, {"operation": "stock_out", "quantity": 10, "reason": "Shipped"})
        self.product.refresh_from_db()
        self.assertEqual(self.product.current_stock, 40)
        self.assertEqual(self.product.reserved_stock, 0)
        self.assertEqual(InventoryMovement.objects.filter(product=self.product).count(), 4)

    def test_csv_and_xlsx_import_validation_skip_and_update(self):
        csv_bytes = (
            "product_name,sku,category,current_stock,reorder_level,unit_price,average_daily_demand,supplier_name,supplier_lead_time_days\n"
            "New Sensor,SENS-99,Electronics,40,15,25.00,4.00,Acme Components,7\n"
            "Updated Pump,PUMP-01,Mechanical,99,20,55.00,4.00,Acme Components,7\n"
            "Bad Stock,BAD-1,Parts,-5,10,10.00,1.00,Acme Components,7\n"
            "Missing Sup,MIS-1,Parts,10,5,10.00,1.00,Unknown Vendor,7\n"
        ).encode("utf-8")

        # Skip mode
        preview_skip = parse_and_validate_bytes(
            file_name="catalog.csv",
            raw_bytes=csv_bytes,
            workspace=self.workspace,
            duplicate_mode=InventoryImportJob.MODE_SKIP,
        )
        self.assertEqual(preview_skip.create_count, 1)
        self.assertEqual(preview_skip.skip_count, 1)
        self.assertEqual(preview_skip.failed_count, 2)

        job = commit_inventory_import(preview=preview_skip, workspace=self.workspace, user=self.user)
        self.assertEqual(job.created_count, 1)
        self.assertEqual(job.skipped_count, 1)
        self.assertEqual(job.failed_count, 2)
        self.assertTrue(Product.objects.filter(workspace=self.workspace, sku="SENS-99").exists())
        self.product.refresh_from_db()
        self.assertEqual(self.product.current_stock, 30)  # skipped

        # Update mode (both SENS-99 created above and PUMP-01 now exist)
        preview_upd = parse_and_validate_bytes(
            file_name="catalog.csv",
            raw_bytes=csv_bytes,
            workspace=self.workspace,
            duplicate_mode=InventoryImportJob.MODE_UPDATE,
        )
        self.assertEqual(preview_upd.update_count, 2)
        commit_inventory_import(preview=preview_upd, workspace=self.workspace, user=self.user)
        self.product.refresh_from_db()
        self.assertEqual(self.product.current_stock, 99)

        # Templates generate valid CSV & XLSX bytes
        self.assertIn("product_name,sku", build_template_csv())
        xlsx_bytes = build_template_xlsx()
        self.assertTrue(xlsx_bytes[:2] == b"PK")

    def test_onboarding_sample_dataset_stays_isolated_to_workspace(self):
        other_user = User.objects.create_user(username="other", password="StrongPassword!123")
        other_ws = get_user_workspace(other_user)

        counts = seed_sample_workspace_data(self.workspace, self.user)
        self.assertEqual(counts["products_created"], 5)
        self.assertEqual(Product.objects.filter(workspace=other_ws).count(), 0)
