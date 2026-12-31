"""
Flexible bulk inventory importer and workspace onboarding helpers.

- Accepts any file extension at upload and parses CSV, TSV, XLSX, XLS, ODS, and JSON files
  with header normalization/aliases; fails gracefully on unreadable or non-tabular files.
- Enforces 5 MB size limit.
- Requires only product_name, category, current_stock, and supplier_name; auto-generates SKUs
  and fills safe defaults for missing optional fields.
- Syncs (creates/updates) suppliers inside the same atomic commit transaction and links
  imported/updated Inventory records to them.
- Supports preview before commit, skip/update duplicate handling, and downloadable CSV error reports.
"""
import csv
import hashlib
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree as ET

import numpy as np
import openpyxl
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ai_copilot.gemini_client import ask_gemini_media
from forecasting.models import DemandRecord
from suppliers.models import Supplier

from .models import InventoryActivity, InventoryImportJob, InventoryMovement, Product

REQUIRED_COLUMNS = [
    "product_name",
    "category",
    "current_stock",
    "supplier_name",
]

OPTIONAL_COLUMNS = [
    "sku",
    "reorder_level",
    "unit_price",
    "average_daily_demand",
    "supplier_lead_time_days",
]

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

HEADER_ALIASES: Dict[str, tuple[str, ...]] = {
    "product_name": ("product_name", "product", "name", "item_name", "item", "product_title", "title"),
    "category": ("category", "cat", "product_category", "item_category"),
    "current_stock": ("current_stock", "stock", "qty", "quantity", "on_hand", "stock_qty", "stock_quantity", "units"),
    "supplier_name": ("supplier_name", "supplier", "vendor_name", "vendor"),
    "sku": ("sku", "item_code", "product_code", "code", "part_number"),
    "reorder_level": ("reorder_level", "reorder", "reorder_point", "min_stock", "minimum_stock", "rop"),
    "unit_price": ("unit_price", "price", "cost", "unit_cost"),
    "average_daily_demand": ("average_daily_demand", "avg_daily_demand", "daily_demand", "demand"),
    "supplier_lead_time_days": (
        "supplier_lead_time_days",
        "lead_time_days",
        "lead_time",
        "delivery_time",
        "average_delivery_time",
        "supplier_lead_time",
    ),
    "supplier_contact_person": ("supplier_contact_person", "supplier_contact", "contact_person", "contact"),
    "supplier_email": ("supplier_email", "vendor_email", "email"),
    "supplier_phone": ("supplier_phone", "vendor_phone", "phone"),
    "supplier_location": ("supplier_location", "vendor_location", "location", "supplier_city", "supplier_address"),
    "supplier_reliability_score": ("supplier_reliability_score", "reliability_score", "supplier_reliability"),
}

_ALIAS_TO_CANONICAL: Dict[str, str] = {
    alias: canonical
    for canonical, aliases in HEADER_ALIASES.items()
    for alias in aliases
}

MAX_IMPORT_BYTES = 5 * 1024 * 1024  # 5 MB
DEFAULT_REORDER_LEVEL = 10
DEFAULT_UNIT_PRICE = Decimal("0.00")
DEFAULT_AVG_DAILY_DEMAND = Decimal("0.00")
DEFAULT_LEAD_TIME_DAYS = 7
DEFAULT_SUPPLIER_RELIABILITY = Decimal("80.00")
_MAX_ODS_REPEAT = 500

_BINARY_SIGNATURES = (
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
    b"%PDF-",
    b"\x7fELF",
    b"MZ",
)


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
    supplier: Optional[Supplier]
    supplier_lead_time_days: int
    action: str  # "create", "update", "skip"
    supplier_name: str = ""
    supplier_lead_time_provided: bool = False
    supplier_metadata: Dict[str, Any] = field(default_factory=dict)
    supplier_action: str = "existing"  # "create", "update", "existing"
    sku_auto_generated: bool = False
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
    extracted_rows_json: bytes = b""
    source_is_image: bool = False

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

    @property
    def suppliers_to_create_count(self) -> int:
        keys = {
            _normalize_supplier_key(r.supplier_name)
            for r in self.valid_rows
            if r.action != "skip" and r.supplier_action == "create" and r.supplier_name
        }
        return len(keys)

    @property
    def suppliers_to_update_count(self) -> int:
        create_keys = {
            _normalize_supplier_key(r.supplier_name)
            for r in self.valid_rows
            if r.action != "skip" and r.supplier_action == "create" and r.supplier_name
        }
        update_keys = {
            _normalize_supplier_key(r.supplier_name)
            for r in self.valid_rows
            if r.action != "skip" and r.supplier_action == "update" and r.supplier_name
        }
        return len(update_keys - create_keys)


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


def _normalize_header(raw: Any) -> str:
    text = str(raw if raw is not None else "").replace("\ufeff", "").strip().lower()
    text = re.sub(r"[\s\-/\.]+", "_", text)
    return re.sub(r"_+", "_", text).strip("_")


def _canonicalize_header(raw: Any) -> str:
    norm = _normalize_header(raw)
    return _ALIAS_TO_CANONICAL.get(norm, norm)


def _clean_supplier_name(name: str) -> str:
    return " ".join((name or "").strip().split())


def _normalize_supplier_key(name: str) -> str:
    return _clean_supplier_name(name).lower()


def _cell_to_str(val: Any) -> str:
    if val is None or isinstance(val, bool):
        return ""
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    return str(val).strip()


def _decode_text_bytes(raw_bytes: bytes) -> str:
    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw_bytes.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise ValueError("Uploaded file could not be decoded as readable text.") from exc
    if any(raw_bytes.startswith(sig) for sig in _BINARY_SIGNATURES):
        raise ValueError(
            "Uploaded file is not a supported tabular file. "
            "Please upload a CSV, TSV, XLSX, XLS, ODS, or JSON file."
        )
    if b"\x00" in raw_bytes[:4096]:
        raise ValueError(
            "Uploaded file appears to be binary or unreadable. "
            "Please upload a CSV, TSV, XLSX, XLS, ODS, or JSON file."
        )
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("Uploaded file text encoding could not be decoded.")


def _canonicalize_row_dict(raw_row: Dict[str, Any]) -> Dict[str, str]:
    normalized_items = []
    for k, v in raw_row.items():
        if k is None:
            continue
        norm_k = _normalize_header(k)
        if not norm_k:
            continue
        val_str = _cell_to_str(v)
        normalized_items.append((norm_k, val_str))

    result: Dict[str, str] = {}
    # Exact canonical column names win first.
    for norm_k, val_str in normalized_items:
        if norm_k in HEADER_ALIASES:
            if norm_k not in result or (not result[norm_k] and val_str):
                result[norm_k] = val_str
    # Map aliases when the canonical key is missing or blank.
    for norm_k, val_str in normalized_items:
        canonical = _ALIAS_TO_CANONICAL.get(norm_k, norm_k)
        if canonical not in result or (not result[canonical] and val_str):
            result[canonical] = val_str
    return result


def _read_delimited_rows(
    raw_bytes: bytes,
    *,
    default_delimiter: str = ",",
    force_delimiter: Optional[str] = None,
) -> tuple[List[str], List[tuple[int, Dict[str, str]]]]:
    text = _decode_text_bytes(raw_bytes)
    if not text.strip():
        raise ValueError("Uploaded file is empty.")

    delimiter = force_delimiter or default_delimiter
    if not force_delimiter:
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
            delimiter = dialect.delimiter
        except csv.Error:
            first_line = text.splitlines()[0]
            if "\t" in first_line and "," not in first_line:
                delimiter = "\t"
            elif ";" in first_line and "," not in first_line:
                delimiter = ";"

    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("File has no header row.")
    raw_headers = [_normalize_header(h) for h in reader.fieldnames if _normalize_header(h)]
    if not raw_headers:
        raise ValueError("File has no valid column headers.")
    headers = [_canonicalize_header(h) for h in raw_headers]

    rows: List[tuple[int, Dict[str, str]]] = []
    for idx, raw in enumerate(reader, start=2):
        # Ignore extra overflow columns stored under key None.
        cleaned = _canonicalize_row_dict({k: v for k, v in raw.items() if k is not None})
        if not any(v for v in cleaned.values()):
            continue
        rows.append((idx, cleaned))
    return headers, rows


def _read_xlsx_rows(raw_bytes: bytes) -> tuple[List[str], List[tuple[int, Dict[str, str]]]]:
    wb = None
    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
        ws = wb.active
        all_rows = list(ws.iter_rows(values_only=True))
    except Exception as exc:
        raise ValueError("Uploaded Excel file could not be opened as a valid .xlsx workbook.") from exc
    finally:
        if wb is not None:
            wb.close()

    if not all_rows:
        raise ValueError("Excel workbook is empty.")
    raw_headers = [_normalize_header(c) for c in all_rows[0]]
    headers = [_canonicalize_header(h) for h in raw_headers if h]
    rows: List[tuple[int, Dict[str, str]]] = []
    for idx, values in enumerate(all_rows[1:], start=2):
        if not any(v is not None and str(v).strip() != "" for v in values):
            continue
        raw_dict = {}
        for col_idx, raw_h in enumerate(raw_headers):
            if raw_h:
                raw_dict[raw_h] = values[col_idx] if col_idx < len(values) else ""
        rows.append((idx, _canonicalize_row_dict(raw_dict)))
    return headers, rows


def _read_xls_rows(raw_bytes: bytes) -> tuple[List[str], List[tuple[int, Dict[str, str]]]]:
    # Handle misnamed .xlsx zip workbooks cleanly.
    if raw_bytes.startswith(b"PK\x03\x04"):
        return _read_xlsx_rows(raw_bytes)

    try:
        import xlrd  # type: ignore[import-not-found]
    except ImportError:
        xlrd = None

    if xlrd is not None:
        try:
            wb = xlrd.open_workbook(file_contents=raw_bytes)
            sheet = wb.sheet_by_index(0)
        except Exception as exc:
            raise ValueError("Uploaded .xls file could not be opened as a valid Excel workbook.") from exc
        if sheet.nrows == 0:
            raise ValueError("Excel workbook is empty.")
        raw_headers = [_normalize_header(sheet.cell_value(0, c)) for c in range(sheet.ncols)]
        headers = [_canonicalize_header(h) for h in raw_headers if h]
        rows: List[tuple[int, Dict[str, str]]] = []
        for r in range(1, sheet.nrows):
            values = [sheet.cell_value(r, c) for c in range(sheet.ncols)]
            if not any(_cell_to_str(v) for v in values):
                continue
            raw_dict = {}
            for c, raw_h in enumerate(raw_headers):
                if raw_h:
                    raw_dict[raw_h] = values[c]
            rows.append((r + 1, _canonicalize_row_dict(raw_dict)))
        return headers, rows

    # Fallback if a text-based file (CSV/TSV) was saved with a .xls extension.
    if not raw_bytes.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1") and b"\x00" not in raw_bytes[:4096]:
        return _read_delimited_rows(raw_bytes, default_delimiter=",")

    raise ValueError(
        "Legacy binary .xls files require the xlrd package. "
        "Please install xlrd or re-save the file as .xlsx or .csv."
    )


def _read_ods_rows(raw_bytes: bytes) -> tuple[List[str], List[tuple[int, Dict[str, str]]]]:
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
            if "content.xml" not in zf.namelist():
                raise ValueError("Invalid .ods file: missing content.xml.")
            xml_bytes = zf.read("content.xml")
        root = ET.fromstring(xml_bytes)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Uploaded .ods file could not be opened as a valid OpenDocument spreadsheet.") from exc

    ns = {
        "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
        "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
        "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    }
    table = root.find(".//table:table", ns)
    if table is None:
        raise ValueError("ODS spreadsheet has no sheets.")

    table_attr_col_rep = f"{{{ns['table']}}}number-columns-repeated"
    table_attr_row_rep = f"{{{ns['table']}}}number-rows-repeated"
    office_attr_val = f"{{{ns['office']}}}value"

    extracted_rows: List[List[str]] = []
    for row_el in table.findall("table:table-row", ns):
        row_values: List[str] = []
        for cell_el in row_el:
            tag_local = cell_el.tag.split("}")[-1]
            if tag_local not in ("table-cell", "covered-table-cell"):
                continue
            col_rep = int(cell_el.attrib.get(table_attr_col_rep, "1") or "1")
            text_parts = ["".join(p.itertext()) for p in cell_el.findall("text:p", ns)]
            cell_text = "\n".join(text_parts).strip()
            if not cell_text and office_attr_val in cell_el.attrib:
                cell_text = cell_el.attrib[office_attr_val].strip()
            if not cell_text and col_rep > _MAX_ODS_REPEAT:
                break
            repeat = min(col_rep, _MAX_ODS_REPEAT)
            row_values.extend([cell_text] * repeat)

        while row_values and row_values[-1] == "":
            row_values.pop()

        row_rep = int(row_el.attrib.get(table_attr_row_rep, "1") or "1")
        if not row_values:
            if row_rep > _MAX_ODS_REPEAT:
                continue
            continue
        for _ in range(min(row_rep, _MAX_ODS_REPEAT)):
            extracted_rows.append(list(row_values))

    if not extracted_rows:
        raise ValueError("ODS spreadsheet is empty.")

    raw_headers = [_normalize_header(c) for c in extracted_rows[0]]
    headers = [_canonicalize_header(h) for h in raw_headers if h]
    rows: List[tuple[int, Dict[str, str]]] = []
    for idx, values in enumerate(extracted_rows[1:], start=2):
        if not any(v.strip() for v in values):
            continue
        raw_dict = {}
        for col_idx, raw_h in enumerate(raw_headers):
            if raw_h:
                raw_dict[raw_h] = values[col_idx] if col_idx < len(values) else ""
        rows.append((idx, _canonicalize_row_dict(raw_dict)))
    return headers, rows


def _read_json_rows(raw_bytes: bytes) -> tuple[List[str], List[tuple[int, Dict[str, str]]]]:
    text = _decode_text_bytes(raw_bytes)
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Uploaded JSON file could not be parsed: {exc.msg}.") from exc

    records: Any = None
    if isinstance(payload, list):
        records = payload
    elif isinstance(payload, dict):
        for key in ("items", "inventory", "products", "rows", "data", "records"):
            if isinstance(payload.get(key), list):
                records = payload[key]
                break
        if records is None:
            list_values = [v for v in payload.values() if isinstance(v, list) and all(isinstance(i, dict) for i in v)]
            if len(list_values) == 1:
                records = list_values[0]
            elif all(not isinstance(v, (dict, list)) for v in payload.values()):
                records = [payload]

    if not isinstance(records, list) or not records:
        raise ValueError("JSON file must contain a non-empty array of product objects.")
    if not all(isinstance(item, dict) for item in records):
        raise ValueError("JSON array must contain object records (key-value pairs per row).")

    raw_headers_seen: List[str] = []
    headers_set = set()
    rows: List[tuple[int, Dict[str, str]]] = []
    for idx, rec in enumerate(records, start=1):
        for k in rec.keys():
            canon = _canonicalize_header(k)
            if canon and canon not in headers_set:
                headers_set.add(canon)
                raw_headers_seen.append(canon)
        cleaned = _canonicalize_row_dict(rec)
        if any(v for v in cleaned.values()):
            rows.append((idx, cleaned))

    if not raw_headers_seen:
        raise ValueError("JSON file has no recognizable field names.")
    return raw_headers_seen, rows


_IMAGE_EXTENSION_MIMES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}

_IMAGE_EXTRACTION_PROMPT = (
    "You are extracting structured inventory data from an uploaded image.\n"
    "Determine whether the image contains a readable table, spreadsheet, invoice line items, "
    "or structured list of inventory products.\n"
    "Return ONLY valid JSON with this exact schema:\n"
    "{\n"
    '  "is_tabular": true or false,\n'
    '  "reason": "short explanation if false or empty",\n'
    '  "rows": [\n'
    "    {\n"
    '      "product_name": "string",\n'
    '      "category": "string",\n'
    '      "current_stock": number or string,\n'
    '      "supplier_name": "string",\n'
    '      "sku": "optional string",\n'
    '      "reorder_level": "optional number or blank",\n'
    '      "unit_price": "optional number or blank",\n'
    '      "average_daily_demand": "optional number or blank",\n'
    '      "supplier_lead_time_days": "optional integer or blank",\n'
    '      "supplier_contact_person": "optional string",\n'
    '      "supplier_email": "optional string",\n'
    '      "supplier_phone": "optional string",\n'
    '      "supplier_location": "optional string"\n'
    "    }\n"
    "  ]\n"
    "}\n"
    "Map synonym headers cleanly (e.g., product/item/name -> product_name, "
    "stock/qty/quantity -> current_stock, supplier/vendor -> supplier_name). "
    "Do NOT invent products or values that are not present in the image; leave missing optional fields as empty strings. "
    "If the image has no readable product table, set is_tabular to false and rows to []."
)


def _detect_image_mime(file_name: str, raw_bytes: bytes) -> Optional[str]:
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw_bytes.startswith(b"RIFF") and raw_bytes[8:12] == b"WEBP":
        return "image/webp"
    lower = (file_name or "").lower()
    for ext, mime in _IMAGE_EXTENSION_MIMES.items():
        if lower.endswith(ext):
            return mime
    return None


def _read_image_rows(raw_bytes: bytes, mime_type: str) -> tuple[List[str], List[tuple[int, Dict[str, str]]], bytes]:
    if not getattr(settings, "GEMINI_API_KEY", ""):
        raise ValueError(
            "Image table extraction requires GEMINI_API_KEY to be configured "
            "(in .env locally or Render environment variables). "
            "Alternatively, upload a CSV, TSV, XLSX, XLS, ODS, or JSON file."
        )

    try:
        reply_text = ask_gemini_media(_IMAGE_EXTRACTION_PROMPT, raw_bytes, mime_type)
    except RuntimeError as exc:
        raise ValueError(f"Could not analyze image for table data: {exc}") from exc

    try:
        payload = json.loads(reply_text)
    except json.JSONDecodeError as exc:
        raise ValueError("Image analysis returned unreadable data. Please retry or upload a CSV/XLSX file.") from exc

    if not isinstance(payload, dict) or not payload.get("is_tabular"):
        reason = ""
        if isinstance(payload, dict) and payload.get("reason"):
            reason = f" ({str(payload['reason']).strip()})"
        raise ValueError(
            f"No readable inventory table was found in the uploaded image{reason}. "
            "Upload a clear table screenshot or a CSV, TSV, XLSX, XLS, ODS, or JSON file."
        )

    raw_records = payload.get("rows")
    if not isinstance(raw_records, list) or not raw_records:
        raise ValueError(
            "No inventory rows could be extracted from the uploaded image. "
            "Upload a clearer table image or a CSV, TSV, XLSX, XLS, ODS, or JSON file."
        )

    extracted_bytes = json.dumps(raw_records, ensure_ascii=False).encode("utf-8")
    headers, rows = _read_json_rows(extracted_bytes)
    return headers, rows, extracted_bytes


def _read_rows_from_bytes(file_name: str, raw_bytes: bytes) -> tuple[List[str], List[tuple[int, Dict[str, str]]]]:
    if not raw_bytes:
        raise ValueError("Uploaded file is empty.")

    lower = (file_name or "").lower()
    if lower.endswith(".csv"):
        return _read_delimited_rows(raw_bytes, default_delimiter=",")
    if lower.endswith(".tsv"):
        return _read_delimited_rows(raw_bytes, default_delimiter="\t", force_delimiter="\t")
    if lower.endswith((".xlsx", ".xlsm")):
        return _read_xlsx_rows(raw_bytes)
    if lower.endswith(".xls"):
        return _read_xls_rows(raw_bytes)
    if lower.endswith(".ods"):
        return _read_ods_rows(raw_bytes)
    if lower.endswith(".json"):
        return _read_json_rows(raw_bytes)

    # Unknown/arbitrary extension: inspect content safely.
    if raw_bytes.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
                names = set(zf.namelist())
                if "xl/workbook.xml" in names:
                    return _read_xlsx_rows(raw_bytes)
                if "content.xml" in names:
                    return _read_ods_rows(raw_bytes)
        except Exception:
            pass
        raise ValueError(
            "Uploaded archive/binary file is not a supported tabular file. "
            "Please upload a CSV, TSV, XLSX, XLS, ODS, or JSON file."
        )

    if raw_bytes.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return _read_xls_rows(raw_bytes)

    text = _decode_text_bytes(raw_bytes)
    stripped = text.lstrip()
    if stripped.startswith(("[", "{")):
        return _read_json_rows(raw_bytes)

    headers, rows = _read_delimited_rows(raw_bytes, default_delimiter=",")
    if len(headers) < 2 and not any(col in headers for col in REQUIRED_COLUMNS):
        raise ValueError(
            "Uploaded file could not be read as a tabular inventory file. "
            "Please upload a CSV, TSV, XLSX, XLS, ODS, or JSON file."
        )
    return headers, rows


def _clean_numeric_str(raw: str) -> str:
    cleaned = (raw or "").strip().replace(",", "")
    for symbol in ("$", "€", "£", "₹"):
        cleaned = cleaned.replace(symbol, "")
    return cleaned.strip()


def _parse_int_field(
    raw: str,
    *,
    field_name: str,
    default: int,
    min_value: int,
    max_value: Optional[int] = None,
    warn_on_blank: bool = False,
) -> tuple[Optional[int], bool, str, str]:
    """Return (value, was_provided, warning, error)."""
    if raw is None or str(raw).strip() == "":
        warning = f"Blank {field_name} defaulted to {default}." if warn_on_blank else ""
        return default, False, warning, ""

    cleaned = _clean_numeric_str(str(raw))
    try:
        dec = Decimal(cleaned)
        if not dec.is_finite():
            raise InvalidOperation
        value = int(dec)
    except (InvalidOperation, ValueError, TypeError):
        return default, False, f"Invalid {field_name} '{raw}' defaulted to {default}.", ""

    if value < min_value:
        if min_value == 0:
            return None, True, "", f"{field_name} cannot be negative."
        return None, True, "", f"{field_name} must be between {min_value} and {max_value}."
    if max_value is not None and value > max_value:
        return None, True, "", f"{field_name} must be between {min_value} and {max_value}."
    return value, True, "", ""


def _parse_decimal_field(
    raw: str,
    *,
    field_name: str,
    default: Decimal,
    min_value: Decimal = Decimal("0.00"),
    max_value: Optional[Decimal] = None,
) -> tuple[Optional[Decimal], bool, str, str]:
    """Return (value, was_provided, warning, error)."""
    if raw is None or str(raw).strip() == "":
        return default, False, "", ""

    cleaned = _clean_numeric_str(str(raw))
    try:
        val = Decimal(cleaned)
        if not val.is_finite():
            raise InvalidOperation
        val = val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        return default, False, f"Invalid {field_name} '{raw}' defaulted to {default}.", ""

    if val < min_value:
        return None, True, "", f"{field_name} cannot be negative."
    if max_value is not None and val > max_value:
        return None, True, "", f"{field_name} must be between {min_value} and {max_value}."
    return val, True, "", ""


def _generate_sku(product_name: str, category: str, supplier_name: str = "") -> str:
    cat_part = re.sub(r"[^A-Z0-9]+", "", (category or "").upper())[:4] or "ITM"
    name_part = re.sub(r"[^A-Z0-9]+", "", (product_name or "").upper())[:10] or "ITEM"
    digest = hashlib.sha1(
        f"{product_name.strip().lower()}|{category.strip().lower()}|{supplier_name.strip().lower()}".encode("utf-8")
    ).hexdigest()[:6].upper()
    return f"{cat_part}-{name_part}-{digest}"[:64]


def _extract_supplier_metadata(row: Dict[str, str], row_warnings: List[str]) -> Dict[str, Any]:
    meta: Dict[str, Any] = {}
    for src_col, model_field in (
        ("supplier_contact_person", "contact_person"),
        ("supplier_email", "email"),
        ("supplier_phone", "phone"),
        ("supplier_location", "location"),
    ):
        val = (row.get(src_col) or "").strip()
        if val:
            meta[model_field] = val

    raw_rel = (row.get("supplier_reliability_score") or "").strip()
    if raw_rel:
        rel_val, provided, rel_warn, rel_err = _parse_decimal_field(
            raw_rel,
            field_name="supplier_reliability_score",
            default=DEFAULT_SUPPLIER_RELIABILITY,
            min_value=Decimal("0.00"),
            max_value=Decimal("100.00"),
        )
        if rel_err:
            row_warnings.append(f"{rel_err} Ignored for supplier sync.")
        elif rel_warn:
            row_warnings.append(rel_warn)
        elif provided and rel_val is not None:
            meta["reliability_score"] = rel_val
    return meta


def _supplier_needs_update(
    supplier: Supplier,
    *,
    lead_time: int,
    lead_time_provided: bool,
    meta: Dict[str, Any],
) -> bool:
    if lead_time_provided and supplier.average_delivery_time != lead_time:
        return True
    for field_name, new_val in meta.items():
        if getattr(supplier, field_name) != new_val:
            return True
    return False


def parse_and_validate_bytes(
    *,
    file_name: str,
    raw_bytes: bytes,
    workspace,
    duplicate_mode: str = InventoryImportJob.MODE_SKIP,
    payload_format: str = "",
) -> ImportPreview:
    """Validate file, normalized headers, defaults, SKU generation, and supplier sync preview."""
    if duplicate_mode not in (InventoryImportJob.MODE_SKIP, InventoryImportJob.MODE_UPDATE):
        duplicate_mode = InventoryImportJob.MODE_SKIP

    if not raw_bytes:
        return ImportPreview(
            file_name=file_name,
            duplicate_mode=duplicate_mode,
            total_rows=0,
            fatal_error="Uploaded file is empty.",
        )

    if len(raw_bytes) > MAX_IMPORT_BYTES:
        return ImportPreview(
            file_name=file_name,
            duplicate_mode=duplicate_mode,
            total_rows=0,
            fatal_error="File exceeds the 5 MB upload limit.",
        )

    extracted_rows_json = b""
    source_is_image = False

    try:
        if payload_format == "json":
            headers, rows = _read_json_rows(raw_bytes)
            source_is_image = _detect_image_mime(file_name, b"") is not None
        else:
            image_mime = _detect_image_mime(file_name, raw_bytes)
            if image_mime is not None:
                headers, rows, extracted_rows_json = _read_image_rows(raw_bytes, image_mime)
                source_is_image = True
            else:
                headers, rows = _read_rows_from_bytes(file_name, raw_bytes)
    except ValueError as exc:
        return ImportPreview(
            file_name=file_name,
            duplicate_mode=duplicate_mode,
            total_rows=0,
            fatal_error=str(exc),
        )
    except Exception:
        return ImportPreview(
            file_name=file_name,
            duplicate_mode=duplicate_mode,
            total_rows=0,
            fatal_error=(
                "Uploaded file could not be parsed. "
                "Please upload a valid CSV, TSV, XLSX, XLS, ODS, JSON, or tabular image file."
            ),
        )

    missing_cols = [c for c in REQUIRED_COLUMNS if c not in headers]
    if missing_cols:
        return ImportPreview(
            file_name=file_name,
            duplicate_mode=duplicate_mode,
            total_rows=0,
            fatal_error=f"Missing required column(s): {', '.join(missing_cols)}",
        )

    suppliers_by_key = {
        _normalize_supplier_key(s.name): s for s in Supplier.objects.filter(workspace=workspace)
    }
    existing_skus = {
        s.upper() for s in Product.objects.filter(workspace=workspace).values_list("sku", flat=True)
    }
    seen_in_file: set[str] = set()

    preview = ImportPreview(
        file_name=file_name,
        duplicate_mode=duplicate_mode,
        total_rows=len(rows),
        extracted_rows_json=extracted_rows_json,
        source_is_image=source_is_image,
    )
    if source_is_image and not payload_format:
        preview.warnings.append(
            "Extracted from image using AI vision — please review every row before confirming import."
        )

    for row_num, row in rows:
        name = (row.get("product_name") or "").strip()
        raw_sku = (row.get("sku") or "").strip().upper()
        category = (row.get("category") or "").strip()
        sup_name = _clean_supplier_name(row.get("supplier_name") or "")
        row_warnings: List[str] = []

        if not name:
            preview.errors.append({"row": row_num, "sku": raw_sku, "error": "product_name is required."})
            continue
        if not category:
            preview.errors.append({"row": row_num, "sku": raw_sku, "error": "category is required."})
            continue
        if not sup_name:
            preview.errors.append({"row": row_num, "sku": raw_sku, "error": "supplier_name is required."})
            continue

        if len(name) > 180:
            name = name[:180]
            row_warnings.append("product_name truncated to 180 characters.")
        if len(category) > 100:
            category = category[:100]
            row_warnings.append("category truncated to 100 characters.")
        if len(sup_name) > 150:
            sup_name = sup_name[:150]
            row_warnings.append("supplier_name truncated to 150 characters.")

        sku_auto_generated = False
        if raw_sku:
            if len(raw_sku) > 64:
                preview.errors.append({"row": row_num, "sku": raw_sku[:64], "error": "sku exceeds 64 characters."})
                continue
            sku = raw_sku
            if sku in seen_in_file:
                preview.errors.append({
                    "row": row_num,
                    "sku": sku,
                    "error": f"Duplicate SKU '{sku}' repeated inside the uploaded file.",
                })
                continue
        else:
            sku_auto_generated = True
            base_sku = _generate_sku(name, category, sup_name)
            sku = base_sku
            suffix = 2
            while sku in seen_in_file:
                tail = f"-{suffix}"
                sku = f"{base_sku[:64 - len(tail)]}{tail}"
                suffix += 1
            row_warnings.append(f"Auto-generated SKU '{sku}'.")

        current_stock, _, stock_warn, stock_err = _parse_int_field(
            row.get("current_stock", ""),
            field_name="current_stock",
            default=0,
            min_value=0,
            warn_on_blank=True,
        )
        if stock_err:
            preview.errors.append({"row": row_num, "sku": sku, "error": stock_err})
            continue
        if stock_warn:
            row_warnings.append(stock_warn)

        reorder_level, _, reorder_warn, reorder_err = _parse_int_field(
            row.get("reorder_level", ""),
            field_name="reorder_level",
            default=DEFAULT_REORDER_LEVEL,
            min_value=0,
            warn_on_blank=False,
        )
        if reorder_err:
            preview.errors.append({"row": row_num, "sku": sku, "error": reorder_err})
            continue
        if reorder_warn:
            row_warnings.append(reorder_warn)

        lead_time, lead_time_provided, lead_warn, lead_err = _parse_int_field(
            row.get("supplier_lead_time_days", ""),
            field_name="supplier_lead_time_days",
            default=DEFAULT_LEAD_TIME_DAYS,
            min_value=1,
            max_value=365,
            warn_on_blank=False,
        )
        if lead_err:
            preview.errors.append({"row": row_num, "sku": sku, "error": lead_err})
            continue
        if lead_warn:
            row_warnings.append(lead_warn)

        unit_price, _, price_warn, price_err = _parse_decimal_field(
            row.get("unit_price", ""),
            field_name="unit_price",
            default=DEFAULT_UNIT_PRICE,
            min_value=Decimal("0.00"),
        )
        if price_err:
            preview.errors.append({"row": row_num, "sku": sku, "error": price_err})
            continue
        if price_warn:
            row_warnings.append(price_warn)

        avg_demand, _, demand_warn, demand_err = _parse_decimal_field(
            row.get("average_daily_demand", ""),
            field_name="average_daily_demand",
            default=DEFAULT_AVG_DAILY_DEMAND,
            min_value=Decimal("0.00"),
        )
        if demand_err:
            preview.errors.append({"row": row_num, "sku": sku, "error": demand_err})
            continue
        if demand_warn:
            row_warnings.append(demand_warn)

        seen_in_file.add(sku)

        sup_meta = _extract_supplier_metadata(row, row_warnings)
        sup_key = _normalize_supplier_key(sup_name)
        supplier = suppliers_by_key.get(sup_key)
        if supplier is None:
            supplier_action = "create"
        elif _supplier_needs_update(
            supplier,
            lead_time=lead_time,
            lead_time_provided=lead_time_provided,
            meta=sup_meta,
        ):
            supplier_action = "update"
        else:
            supplier_action = "existing"

        if sku in existing_skus:
            action = "update" if duplicate_mode == InventoryImportJob.MODE_UPDATE else "skip"
            row_warnings.append(f"SKU '{sku}' already exists in workspace ({action}).")
        else:
            action = "create"

        warning_text = " ".join(row_warnings)
        if warning_text:
            preview.warnings.append(f"Row {row_num}: {warning_text}")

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
                supplier_name=sup_name,
                supplier_lead_time_provided=lead_time_provided,
                supplier_metadata=sup_meta,
                supplier_action=supplier_action,
                sku_auto_generated=sku_auto_generated,
                warning=warning_text,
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
    """Persist validated rows and upsert suppliers atomically, recording an InventoryImportJob."""
    created_count = 0
    updated_count = 0
    skipped_count = 0
    created_supplier_ids: set[int] = set()
    updated_supplier_ids: set[int] = set()

    suppliers_by_key = {
        _normalize_supplier_key(s.name): s
        for s in Supplier.objects.select_for_update().filter(workspace=workspace)
    }

    for item in preview.valid_rows:
        if item.action == "skip":
            skipped_count += 1
            continue

        clean_sup_name = _clean_supplier_name(
            item.supplier_name or (item.supplier.name if item.supplier else "")
        )
        sup_key = _normalize_supplier_key(clean_sup_name)
        meta = item.supplier_metadata or {}
        supplier = suppliers_by_key.get(sup_key)

        if supplier is None:
            lead_time = (
                item.supplier_lead_time_days
                if item.supplier_lead_time_provided
                else DEFAULT_LEAD_TIME_DAYS
            )
            supplier = Supplier.objects.create(
                workspace=workspace,
                name=clean_sup_name[:150],
                contact_person=meta.get("contact_person", "")[:120],
                email=meta.get("email", ""),
                phone=meta.get("phone", "")[:40],
                location=meta.get("location", "")[:150],
                average_delivery_time=min(max(lead_time, 1), 365),
                reliability_score=meta.get("reliability_score", DEFAULT_SUPPLIER_RELIABILITY),
                is_demo=False,
            )
            suppliers_by_key[sup_key] = supplier
            created_supplier_ids.add(supplier.pk)
        else:
            sup_update_fields: List[str] = []
            if (
                item.supplier_lead_time_provided
                and supplier.average_delivery_time != item.supplier_lead_time_days
            ):
                supplier.average_delivery_time = min(max(item.supplier_lead_time_days, 1), 365)
                sup_update_fields.append("average_delivery_time")
            for field_name, max_len in (
                ("contact_person", 120),
                ("email", 254),
                ("phone", 40),
                ("location", 150),
            ):
                val = meta.get(field_name)
                if val and getattr(supplier, field_name) != val[:max_len]:
                    setattr(supplier, field_name, val[:max_len])
                    sup_update_fields.append(field_name)
            if "reliability_score" in meta and supplier.reliability_score != meta["reliability_score"]:
                supplier.reliability_score = meta["reliability_score"]
                sup_update_fields.append("reliability_score")
            if sup_update_fields:
                sup_update_fields.append("updated_at")
                supplier.save(update_fields=sup_update_fields)
                if supplier.pk not in created_supplier_ids:
                    updated_supplier_ids.add(supplier.pk)

        if item.action == "update":
            prod = Product.objects.select_for_update().get(workspace=workspace, sku=item.sku)
            prev_stock = prod.current_stock
            prod.name = item.product_name
            prod.category = item.category
            prod.current_stock = item.current_stock
            prod.reorder_level = item.reorder_level
            prod.unit_price = item.unit_price
            prod.average_daily_demand = item.average_daily_demand
            prod.supplier = supplier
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
                supplier=supplier,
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

    job = InventoryImportJob.objects.create(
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
    job.suppliers_created = len(created_supplier_ids)
    job.suppliers_updated = len(updated_supplier_ids)
    return job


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
