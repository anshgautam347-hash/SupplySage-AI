"""
Validated CSV and Excel (.xlsx) inventory importer and workspace onboarding helpers.

- Enforces file extension and 5 MB size limit.
- Matches supplier_name strictly within the user's workspace (never auto-creates duplicate suppliers).
- Supports preview before commit, skip/update duplicate handling, atomic transactions,
  and downloadable CSV error reports.
"""
import csv
import io
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List

import numpy as np
import openpyxl
from django.db import transaction
from django.utils import timezone

from forecasting.models import DemandRecord
from suppliers.models import Supplier

from .models import InventoryActivity, InventoryImportJob, InventoryMovement, Product

EXPECTED_COLUMNS = [
    "product_name",
    "sku",
    "category",
    "current_stock",
    "reorder_level",
    "unit_price",
    "average_daily_demand",
    "supplier_name",
    "supplier_lead_time_days",
]

MAX_IMPORT_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_EXTENSIONS = (".csv", ".xlsx")


@dataclass
class ParsedRow:
    row_number: int
    product_name: str
    sku: str
    category: str
    current_stock: int
    reorder_level: int
    unit_price: Decimal
    average_daily_demand: Decimal
    supplier: Supplier
    supplier_lead_time_days: int
    action: str  # "create", "update", "skip"
    warning: str = ""


@dataclass
class ImportPreview:
    file_name: str
    duplicate_mode: str
    total_rows: int
    valid_rows: List[ParsedRow] = field(default_factory=list)
    errors: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    fatal_error: str = ""

    @property
    def create_count(self) -> int:
        return sum(1 for r in self.valid_rows if r.action == "create")

    @property
    def update_count(self) -> int:
        return sum(1 for r in self.valid_rows if r.action == "update")

    @property
    def skip_count(self) -> int:
        return sum(1 for r in self.valid_rows if r.action == "skip")

    @property
    def failed_count(self) -> int:
        return len(self.errors)


def build_template_csv() -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(EXPECTED_COLUMNS)
    writer.writerow([
        "Industrial Optical Sensor",
        "ELEC-101",
        "Electronics",
        "45",
        "25",
        "84.50",
        "6.50",
        "Sample Components Co",
        "7",
    ])
    return buf.getvalue()


def build_template_xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Inventory Import"
    ws.append(EXPECTED_COLUMNS)
    ws.append([
        "Industrial Optical Sensor",
        "ELEC-101",
        "Electronics",
        45,
        25,
        84.50,
        6.50,
        "Sample Components Co",
        7,
    ])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _read_rows_from_bytes(file_name: str, raw_bytes: bytes) -> tuple[List[str], List[tuple[int, Dict[str, str]]]]:
    lower = file_name.lower()
    if lower.endswith(".csv"):
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("CSV file must be UTF-8 encoded.") from exc
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ValueError("CSV file has no header row.")
        headers = [h.strip().lower() for h in reader.fieldnames if h]
        rows = []
        for idx, raw in enumerate(reader, start=2):
            cleaned = {k.strip().lower(): (v or "").strip() for k, v in raw.items() if k}
            rows.append((idx, cleaned))
        return headers, rows

    if lower.endswith(".xlsx"):
        try:
            wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        except Exception as exc:
            raise ValueError("Uploaded .xlsx file could not be opened as a valid Excel workbook.") from exc
        ws = wb.active
        all_rows = list(ws.iter_rows(values_only=True))
        if not all_rows:
            raise ValueError("Excel workbook is empty.")
        headers = [str(c or "").strip().lower() for c in all_rows[0]]
        rows = []
        for idx, values in enumerate(all_rows[1:], start=2):
            if not any(v is not None and str(v).strip() != "" for v in values):
                continue
            row_dict = {}
            for col_idx, header in enumerate(headers):
                if header:
                    val = values[col_idx] if col_idx < len(values) else ""
                    row_dict[header] = "" if val is None else str(val).strip()
            rows.append((idx, row_dict))
        return headers, rows

    raise ValueError("Unsupported file format. Upload a .csv or .xlsx file.")


def parse_and_validate_bytes(
    *,
    file_name: str,
    raw_bytes: bytes,
    workspace,
    duplicate_mode: str = InventoryImportJob.MODE_SKIP,
) -> ImportPreview:
    """Validate file, headers, data types, and workspace-scoped supplier/SKU rules."""
    if duplicate_mode not in (InventoryImportJob.MODE_SKIP, InventoryImportJob.MODE_UPDATE):
        duplicate_mode = InventoryImportJob.MODE_SKIP

    if not file_name.lower().endswith(ALLOWED_EXTENSIONS):
        return ImportPreview(
            file_name=file_name,
            duplicate_mode=duplicate_mode,
            total_rows=0,
            fatal_error="Only .csv and .xlsx files are supported.",
        )
    if len(raw_bytes) > MAX_IMPORT_BYTES:
        return ImportPreview(
            file_name=file_name,
            duplicate_mode=duplicate_mode,
            total_rows=0,
            fatal_error="File exceeds the 5 MB upload limit.",
        )

    try:
        headers, rows = _read_rows_from_bytes(file_name, raw_bytes)
    except ValueError as exc:
        return ImportPreview(
            file_name=file_name,
            duplicate_mode=duplicate_mode,
            total_rows=0,
            fatal_error=str(exc),
        )

    missing_cols = [c for c in EXPECTED_COLUMNS if c not in headers]
    if missing_cols:
        return ImportPreview(
            file_name=file_name,
            duplicate_mode=duplicate_mode,
            total_rows=0,
            fatal_error=f"Missing required column(s): {', '.join(missing_cols)}",
        )

    suppliers_by_name = {
        s.name.strip().lower(): s for s in Supplier.objects.filter(workspace=workspace)
    }
    existing_skus = set(
        Product.objects.filter(workspace=workspace).values_list("sku", flat=True)
    )
    seen_in_file = set()

    preview = ImportPreview(
        file_name=file_name,
        duplicate_mode=duplicate_mode,
        total_rows=len(rows),
    )

    for row_num, row in rows:
        name = row.get("product_name", "").strip()
        sku = row.get("sku", "").strip().upper()
        category = row.get("category", "").strip()
        sup_name = row.get("supplier_name", "").strip()

        if not name:
            preview.errors.append({"row": row_num, "sku": sku, "error": "product_name is required."})
            continue
        if not sku:
            preview.errors.append({"row": row_num, "sku": "", "error": "sku is required."})
            continue
        if not category:
            preview.errors.append({"row": row_num, "sku": sku, "error": "category is required."})
            continue

        supplier = suppliers_by_name.get(sup_name.lower())
        if not supplier:
            preview.errors.append({
                "row": row_num,
                "sku": sku,
                "error": f"Supplier '{sup_name}' does not exist in your workspace. Create the supplier first.",
            })
            continue

        try:
            current_stock = int(float(row.get("current_stock", "")))
            reorder_level = int(float(row.get("reorder_level", "")))
            lead_time = int(float(row.get("supplier_lead_time_days", "")))
            if current_stock < 0 or reorder_level < 0:
                raise ValueError("Stock and reorder level cannot be negative.")
            if lead_time < 1 or lead_time > 365:
                raise ValueError("supplier_lead_time_days must be between 1 and 365.")
        except (TypeError, ValueError) as exc:
            preview.errors.append({"row": row_num, "sku": sku, "error": f"Invalid integer quantity/lead time: {exc}"})
            continue

        try:
            unit_price = Decimal(row.get("unit_price", ""))
            avg_demand = Decimal(row.get("average_daily_demand", ""))
            if unit_price < Decimal("0.00") or avg_demand < Decimal("0.00"):
                raise ValueError("Price and daily demand cannot be negative.")
        except (InvalidOperation, ValueError) as exc:
            preview.errors.append({"row": row_num, "sku": sku, "error": f"Invalid decimal price/demand: {exc}"})
            continue

        if sku in seen_in_file:
            preview.errors.append({
                "row": row_num,
                "sku": sku,
                "error": f"Duplicate SKU '{sku}' repeated inside the uploaded file.",
            })
            continue
        seen_in_file.add(sku)

        warning = ""
        if sku in existing_skus:
            action = "update" if duplicate_mode == InventoryImportJob.MODE_UPDATE else "skip"
            warning = f"SKU '{sku}' already exists in workspace ({action})."
            preview.warnings.append(f"Row {row_num}: {warning}")
        else:
            action = "create"

        preview.valid_rows.append(
            ParsedRow(
                row_number=row_num,
                product_name=name,
                sku=sku,
                category=category,
                current_stock=current_stock,
                reorder_level=reorder_level,
                unit_price=unit_price,
                average_daily_demand=avg_demand,
                supplier=supplier,
                supplier_lead_time_days=lead_time,
                action=action,
                warning=warning,
            )
        )

    return preview


def _build_error_csv(errors: List[Dict[str, Any]]) -> str:
    if not errors:
        return ""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["row", "sku", "error"])
    for err in errors:
        writer.writerow([err.get("row", ""), err.get("sku", ""), err.get("error", "")])
    return buf.getvalue()


@transaction.atomic
def commit_inventory_import(
    *,
    preview: ImportPreview,
    workspace,
    user,
) -> InventoryImportJob:
    """Persist validated rows atomically and record an InventoryImportJob."""
    created_count = 0
    updated_count = 0
    skipped_count = 0

    for item in preview.valid_rows:
        if item.action == "skip":
            skipped_count += 1
            continue

        if item.action == "update":
            prod = Product.objects.select_for_update().get(workspace=workspace, sku=item.sku)
            prev_stock = prod.current_stock
            prod.name = item.product_name
            prod.category = item.category
            prod.current_stock = item.current_stock
            prod.reorder_level = item.reorder_level
            prod.unit_price = item.unit_price
            prod.average_daily_demand = item.average_daily_demand
            prod.supplier = item.supplier
            prod.supplier_lead_time_days = item.supplier_lead_time_days
            prod.save()
            delta = prod.current_stock - prev_stock
            InventoryActivity.objects.create(
                product=prod,
                action=InventoryActivity.ACTION_UPDATED,
                quantity_delta=delta,
                stock_after=prod.current_stock,
                notes=f"Updated via bulk import ({preview.file_name}).",
                performed_by=user,
            )
            if delta != 0:
                InventoryMovement.objects.create(
                    product=prod,
                    movement_type=InventoryMovement.TYPE_ADJUSTED,
                    quantity=delta,
                    physical_stock_after=prod.current_stock,
                    reference=preview.file_name[:100],
                    reason="Bulk inventory import update",
                    performed_by=user,
                )
            updated_count += 1
        else:
            prod = Product.objects.create(
                workspace=workspace,
                name=item.product_name,
                sku=item.sku,
                category=item.category,
                current_stock=item.current_stock,
                reorder_level=item.reorder_level,
                unit_price=item.unit_price,
                average_daily_demand=item.average_daily_demand,
                supplier=item.supplier,
                supplier_lead_time_days=item.supplier_lead_time_days,
                is_demo=False,
            )
            InventoryActivity.objects.create(
                product=prod,
                action=InventoryActivity.ACTION_CREATED,
                quantity_delta=prod.current_stock,
                stock_after=prod.current_stock,
                notes=f"Imported from {preview.file_name}.",
                performed_by=user,
            )
            if prod.current_stock > 0:
                InventoryMovement.objects.create(
                    product=prod,
                    movement_type=InventoryMovement.TYPE_RECEIVED,
                    quantity=prod.current_stock,
                    physical_stock_after=prod.current_stock,
                    reference=preview.file_name[:100],
                    reason="Initial stock via bulk import",
                    performed_by=user,
                )
            created_count += 1

    return InventoryImportJob.objects.create(
        workspace=workspace,
        uploaded_by=user,
        file_name=preview.file_name,
        duplicate_mode=preview.duplicate_mode,
        total_rows=preview.total_rows,
        created_count=created_count,
        updated_count=updated_count,
        skipped_count=skipped_count,
        failed_count=preview.failed_count,
        error_report_csv=_build_error_csv(preview.errors),
    )


@transaction.atomic
def seed_sample_workspace_data(workspace, user) -> Dict[str, int]:
    """
    Populate a clearly labelled demonstration dataset strictly inside the user's workspace.
    Never touches other workspaces or global records.
    """
    sample_suppliers = [
        ("Apex Precision Components", "Elena Vance", "evance@apex.example", "+1-555-0142", "Chicago, USA", 7, Decimal("94.50")),
        ("Pacific Rim Logistics", "Kenji Takahashi", "ktakahashi@pacific.example", "+81-3-5550-0188", "Osaka, Japan", 16, Decimal("84.00")),
        ("Delta Packaging Systems", "Marcus Holloway", "mholloway@delta.example", "+1-555-0177", "Dallas, USA", 5, Decimal("91.80")),
    ]
    sup_map = {}
    sup_created = 0
    for name, contact, email, phone, loc, lead, rel in sample_suppliers:
        sup, created = Supplier.objects.get_or_create(
            workspace=workspace,
            name=name,
            defaults={
                "contact_person": contact,
                "email": email,
                "phone": phone,
                "location": loc,
                "average_delivery_time": lead,
                "reliability_score": rel,
                "is_demo": True,
            },
        )
        sup_map[name] = sup
        if created:
            sup_created += 1

    sample_products = [
        ("Industrial Optical Sensor", "DEMO-ELEC-101", "Electronics", 18, 45, "84.50", "9.50", "Pacific Rim Logistics", 16),
        ("Brushless Cooling Fan", "DEMO-ELEC-102", "Electronics", 95, 80, "24.50", "7.20", "Apex Precision Components", 7),
        ("Corrugated Shipping Box", "DEMO-PKG-201", "Packaging", 620, 180, "2.85", "22.00", "Delta Packaging Systems", 5),
        ("24V Power Supply Unit", "DEMO-ELEC-103", "Electronics", 310, 75, "58.00", "6.20", "Apex Precision Components", 7),
        ("Heavy-Duty Pallet Wrap", "DEMO-PKG-202", "Packaging", 12, 35, "28.00", "7.00", "Delta Packaging Systems", 5),
    ]

    today = timezone.localdate()
    prod_created = 0
    demand_created = 0
    for idx, (name, sku, cat, stock, reorder, price, avg_dem, sup_name, lead) in enumerate(sample_products):
        prod, created = Product.objects.get_or_create(
            workspace=workspace,
            sku=sku,
            defaults={
                "name": name,
                "category": cat,
                "current_stock": stock,
                "reorder_level": reorder,
                "unit_price": Decimal(price),
                "average_daily_demand": Decimal(avg_dem),
                "supplier": sup_map[sup_name],
                "supplier_lead_time_days": lead,
                "is_demo": True,
            },
        )
        if created:
            prod_created += 1
            InventoryActivity.objects.create(
                product=prod,
                action=InventoryActivity.ACTION_SEEDED,
                quantity_delta=stock,
                stock_after=stock,
                notes="Sample workspace onboarding dataset loaded.",
                performed_by=user,
            )

        rng = np.random.default_rng(100 + idx)
        base = float(avg_dem)
        for offset in range(21, 0, -1):
            rec_date = today - timedelta(days=offset)
            units = max(0, int(round(base + rng.normal(0, max(1.0, base * 0.15)))))
            _, d_created = DemandRecord.objects.get_or_create(
                product=prod,
                date=rec_date,
                defaults={"units_demanded": units, "is_demo": True},
            )
            if d_created:
                demand_created += 1

    return {
        "suppliers_created": sup_created,
        "products_created": prod_created,
        "demand_records_created": demand_created,
    }
