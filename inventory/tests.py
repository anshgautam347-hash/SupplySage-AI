import io
import json
import re
import zipfile
from decimal import Decimal
from unittest.mock import patch

import openpyxl
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import TestCase, override_settings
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
            "New Vendor Item,NEWV-1,Parts,10,5,10.00,1.00,Unknown Vendor,12\n"
        ).encode("utf-8")

        # Skip mode: Unknown Vendor is now allowed and queued for auto-creation; only negative stock fails.
        preview_skip = parse_and_validate_bytes(
            file_name="catalog.csv",
            raw_bytes=csv_bytes,
            workspace=self.workspace,
            duplicate_mode=InventoryImportJob.MODE_SKIP,
        )
        self.assertEqual(preview_skip.create_count, 2)
        self.assertEqual(preview_skip.skip_count, 1)
        self.assertEqual(preview_skip.failed_count, 1)
        self.assertEqual(preview_skip.suppliers_to_create_count, 1)
        # Preview must not write suppliers to the DB.
        self.assertFalse(Supplier.objects.filter(workspace=self.workspace, name="Unknown Vendor").exists())

        job = commit_inventory_import(preview=preview_skip, workspace=self.workspace, user=self.user)
        self.assertEqual(job.created_count, 2)
        self.assertEqual(job.skipped_count, 1)
        self.assertEqual(job.failed_count, 1)
        self.assertEqual(job.suppliers_created, 1)
        self.assertTrue(Product.objects.filter(workspace=self.workspace, sku="SENS-99").exists())
        new_vendor_prod = Product.objects.get(workspace=self.workspace, sku="NEWV-1")
        new_vendor = Supplier.objects.get(workspace=self.workspace, name="Unknown Vendor")
        self.assertEqual(new_vendor.average_delivery_time, 12)
        self.assertEqual(new_vendor_prod.supplier_id, new_vendor.id)
        self.product.refresh_from_db()
        self.assertEqual(self.product.current_stock, 30)  # skipped

        # Update mode (SENS-99, NEWV-1, and PUMP-01 all exist)
        preview_upd = parse_and_validate_bytes(
            file_name="catalog.csv",
            raw_bytes=csv_bytes,
            workspace=self.workspace,
            duplicate_mode=InventoryImportJob.MODE_UPDATE,
        )
        self.assertEqual(preview_upd.update_count, 3)
        commit_inventory_import(preview=preview_upd, workspace=self.workspace, user=self.user)
        self.product.refresh_from_db()
        self.assertEqual(self.product.current_stock, 99)

        # Templates generate valid CSV & XLSX bytes
        self.assertIn("product_name,sku", build_template_csv())
        xlsx_bytes = build_template_xlsx()
        self.assertTrue(xlsx_bytes[:2] == b"PK")

    def test_aliases_defaults_auto_sku_and_duplicate_modes(self):
        tsv_bytes = (
            "Product\tCategory\tQty\tSupplier\n"
            "Relay Switch\tElectronics\t\t  acme components  \n"
            "Cable Tie\tHardware\tabc\tNew Global Supply\n"
        ).encode("utf-8")

        preview = parse_and_validate_bytes(
            file_name="minimal.tsv",
            raw_bytes=tsv_bytes,
            workspace=self.workspace,
            duplicate_mode=InventoryImportJob.MODE_SKIP,
        )
        self.assertEqual(preview.fatal_error, "")
        self.assertEqual(preview.failed_count, 0)
        self.assertEqual(preview.create_count, 2)
        self.assertTrue(preview.valid_rows[0].sku_auto_generated)
        self.assertEqual(preview.valid_rows[0].current_stock, 0)
        self.assertEqual(preview.valid_rows[0].reorder_level, 10)
        self.assertEqual(preview.valid_rows[0].unit_price, Decimal("0.00"))
        self.assertEqual(preview.valid_rows[0].average_daily_demand, Decimal("0.00"))
        self.assertEqual(preview.valid_rows[0].supplier_lead_time_days, 7)
        self.assertTrue(any("current_stock" in w for w in preview.warnings))

        commit_inventory_import(preview=preview, workspace=self.workspace, user=self.user)
        # Existing supplier matched case-insensitively with whitespace trimmed; existing lead time preserved.
        self.assertEqual(Supplier.objects.filter(workspace=self.workspace).count(), 2)
        self.supplier.refresh_from_db()
        self.assertEqual(self.supplier.average_delivery_time, 7)
        self.assertEqual(self.supplier.contact_person, "Jane")
        relay = Product.objects.get(workspace=self.workspace, name="Relay Switch")
        self.assertEqual(relay.supplier_id, self.supplier.id)

        # Re-importing the exact same SKU-less file respects skip mode.
        preview_re_skip = parse_and_validate_bytes(
            file_name="minimal.tsv",
            raw_bytes=tsv_bytes,
            workspace=self.workspace,
            duplicate_mode=InventoryImportJob.MODE_SKIP,
        )
        self.assertEqual(preview_re_skip.skip_count, 2)
        self.assertEqual(preview_re_skip.create_count, 0)

        # And respects update mode.
        preview_re_upd = parse_and_validate_bytes(
            file_name="minimal.tsv",
            raw_bytes=tsv_bytes,
            workspace=self.workspace,
            duplicate_mode=InventoryImportJob.MODE_UPDATE,
        )
        self.assertEqual(preview_re_upd.update_count, 2)

    def test_supplier_metadata_sync_updates_only_provided_fields(self):
        payload = json.dumps({
            "items": [
                {
                    "name": "Servo Motor",
                    "category": "Robotics",
                    "stock": 14,
                    "supplier": "acme components",
                    "lead_time": 11,
                    "supplier_location": "Detroit, USA",
                }
            ]
        }).encode("utf-8")

        preview = parse_and_validate_bytes(
            file_name="stock.json",
            raw_bytes=payload,
            workspace=self.workspace,
        )
        self.assertEqual(preview.fatal_error, "")
        self.assertEqual(preview.suppliers_to_update_count, 1)
        job = commit_inventory_import(preview=preview, workspace=self.workspace, user=self.user)
        self.assertEqual(job.suppliers_updated, 1)
        self.supplier.refresh_from_db()
        self.assertEqual(self.supplier.average_delivery_time, 11)
        self.assertEqual(self.supplier.location, "Detroit, USA")
        # Omitted metadata fields must stay preserved.
        self.assertEqual(self.supplier.contact_person, "Jane")
        self.assertEqual(self.supplier.email, "jane@acme.example")
        self.assertEqual(self.supplier.phone, "123")

    def test_ods_and_xlsx_parsing_and_graceful_non_tabular_failure(self):
        # Minimal valid ODS zip archive in memory
        content_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<office:document-content '
            'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            '<office:body><office:spreadsheet><table:table table:name="Sheet1">'
            '<table:table-row>'
            '<table:table-cell><text:p>product</text:p></table:table-cell>'
            '<table:table-cell><text:p>category</text:p></table:table-cell>'
            '<table:table-cell><text:p>qty</text:p></table:table-cell>'
            '<table:table-cell><text:p>supplier</text:p></table:table-cell>'
            '</table:table-row>'
            '<table:table-row>'
            '<table:table-cell><text:p>ODS Bolt</text:p></table:table-cell>'
            '<table:table-cell><text:p>Fasteners</text:p></table:table-cell>'
            '<table:table-cell office:value="25"><text:p>25</text:p></table:table-cell>'
            '<table:table-cell><text:p>ODS Vendor</text:p></table:table-cell>'
            '</table:table-row>'
            '</table:table></office:spreadsheet></office:body></office:document-content>'
        ).encode("utf-8")
        ods_buf = io.BytesIO()
        with zipfile.ZipFile(ods_buf, "w") as zf:
            zf.writestr("content.xml", content_xml)

        ods_preview = parse_and_validate_bytes(
            file_name="items.ods",
            raw_bytes=ods_buf.getvalue(),
            workspace=self.workspace,
        )
        self.assertEqual(ods_preview.fatal_error, "")
        self.assertEqual(ods_preview.create_count, 1)
        self.assertEqual(ods_preview.valid_rows[0].current_stock, 25)

        # XLSX with alias headers
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Name", "Category", "Stock", "Vendor"])
        ws.append(["Excel Valve", "Hydraulics", 8, "Acme Components"])
        xlsx_buf = io.BytesIO()
        wb.save(xlsx_buf)
        xlsx_preview = parse_and_validate_bytes(
            file_name="items.xlsx",
            raw_bytes=xlsx_buf.getvalue(),
            workspace=self.workspace,
        )
        self.assertEqual(xlsx_preview.fatal_error, "")
        self.assertEqual(xlsx_preview.create_count, 1)

        # Non-tabular / unreadable files fail gracefully without raising.
        for fname, raw in (
            ("photo.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"),
            ("doc.pdf", b"%PDF-1.4\n%binary"),
            ("bad.json", b"{not valid json"),
            ("notes.txt", b"Just a plain paragraph with no tabular columns."),
            ("corrupt.ods", b"not a zip file"),
            ("corrupt.xlsx", b"not an xlsx file"),
        ):
            res = parse_and_validate_bytes(file_name=fname, raw_bytes=raw, workspace=self.workspace)
            self.assertTrue(res.fatal_error, f"Expected graceful error for {fname}")

    def test_import_page_ui_copy_accept_attr_and_graceful_upload_error(self):
        self.client.force_login(self.user)
        url = reverse("inventory:import")
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'accept="*/*"')
        self.assertContains(
            resp,
            "Minimum required columns: product_name, category, current_stock, supplier_name. "
            "Optional fields (sku, reorder_level, unit_price, average_daily_demand, supplier_lead_time_days) "
            "are auto-filled if missing and can be edited later in Inventory. "
            "Suppliers are auto-created or updated in Suppliers on import.",
        )

        # Uploading a PNG without GEMINI_API_KEY returns HTTP 200 with a clear message.
        png_upload = SimpleUploadedFile("image.png", b"\x89PNG\r\n\x1a\n\x00\x00", content_type="image/png")
        with override_settings(GEMINI_API_KEY=""):
            post_resp = self.client.post(url, {"stage": "preview", "import_file": png_upload})
        self.assertEqual(post_resp.status_code, 200)
        self.assertContains(post_resp, "GEMINI_API_KEY")

    @override_settings(GEMINI_API_KEY="test-key-not-real")
    @patch("inventory.importers.ask_gemini_media")
    def test_image_table_extraction_preview_and_commit_reuses_json(self, mock_vision):
        png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake"
        mock_vision.return_value = json.dumps({
            "is_tabular": True,
            "reason": "",
            "rows": [
                {
                    "product_name": "Photo Sensor",
                    "category": "Electronics",
                    "current_stock": 18,
                    "supplier_name": "Vision Supply Co",
                }
            ],
        })

        self.client.force_login(self.user)
        url = reverse("inventory:import")
        upload = SimpleUploadedFile("table.png", png_bytes, content_type="image/png")
        preview_resp = self.client.post(url, {"stage": "preview", "duplicate_mode": "skip", "import_file": upload})
        self.assertEqual(preview_resp.status_code, 200)
        self.assertContains(preview_resp, "Photo Sensor")
        self.assertContains(preview_resp, "Vision Supply Co")
        self.assertContains(preview_resp, "AI vision")
        self.assertEqual(mock_vision.call_count, 1)

        html = preview_resp.content.decode()
        payload_match = re.search(r'name="encoded_payload" value="([^"]+)"', html)
        fmt_match = re.search(r'name="payload_format" value="([^"]+)"', html)
        self.assertIsNotNone(payload_match)
        self.assertEqual(fmt_match.group(1), "json")

        commit_resp = self.client.post(
            url,
            {
                "stage": "commit",
                "file_name": "table.png",
                "duplicate_mode": "skip",
                "payload_format": "json",
                "encoded_payload": payload_match.group(1),
            },
            follow=True,
        )
        self.assertEqual(commit_resp.status_code, 200)
        # Commit must NOT call Gemini a second time.
        self.assertEqual(mock_vision.call_count, 1)
        prod = Product.objects.get(workspace=self.workspace, name="Photo Sensor")
        sup = Supplier.objects.get(workspace=self.workspace, name="Vision Supply Co")
        self.assertEqual(prod.supplier_id, sup.id)
        self.assertEqual(prod.current_stock, 18)
        self.assertEqual(prod.reorder_level, 10)
        self.assertEqual(prod.supplier_lead_time_days, 7)

        # Non-tabular image reply fails gracefully.
        mock_vision.return_value = json.dumps({"is_tabular": False, "reason": "landscape photo", "rows": []})
        res = parse_and_validate_bytes(file_name="cat.jpg", raw_bytes=b"\xff\xd8\xff\xe0", workspace=self.workspace)
        self.assertIn("No readable inventory table", res.fatal_error)
        self.assertIn("landscape photo", res.fatal_error)

    def test_onboarding_sample_dataset_stays_isolated_to_workspace(self):
        other_user = User.objects.create_user(username="other", password="StrongPassword!123")
        other_ws = get_user_workspace(other_user)

        counts = seed_sample_workspace_data(self.workspace, self.user)
        self.assertEqual(counts["products_created"], 5)
        self.assertEqual(Product.objects.filter(workspace=other_ws).count(), 0)
