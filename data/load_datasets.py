"""Load data/suppliers.csv, inventory.csv, historical_demand.csv into SupplySage AI.
Run from the repo root:  python data/load_datasets.py
Idempotent: re-running updates matching rows and never creates duplicates."""
import csv, os, sys
from decimal import Decimal
from pathlib import Path
import django

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "supplysage.settings")
django.setup()

from django.db import transaction
from suppliers.models import Supplier
from inventory.models import Product
from forecasting.models import DemandRecord

D = Path(__file__).resolve().parent
rd = lambda n: list(csv.DictReader(open(D / n, newline="", encoding="utf-8")))

@transaction.atomic
def run():
    sm = {}
    for r in rd("suppliers.csv"):
        s, _ = Supplier.objects.update_or_create(name=r["name"], defaults=dict(
            contact_person=r["contact_person"], email=r["email"], phone=r["phone"],
            location=r["location"], average_delivery_time=int(r["average_delivery_time"]),
            reliability_score=Decimal(r["reliability_score"]), is_demo=True))
        sm[s.name] = s
    pm = {}
    for r in rd("inventory.csv"):
        p, _ = Product.objects.update_or_create(sku=r["sku"].upper(), defaults=dict(
            name=r["name"], category=r["category"], current_stock=int(r["current_stock"]),
            reorder_level=int(r["reorder_level"]), unit_price=Decimal(r["unit_price"]),
            average_daily_demand=Decimal(r["average_daily_demand"]),
            supplier=sm[r["supplier_name"]],
            supplier_lead_time_days=int(r["supplier_lead_time_days"]), is_demo=True))
        pm[p.sku] = p
    n = 0
    for r in rd("historical_demand.csv"):
        _, c = DemandRecord.objects.update_or_create(
            product=pm[r["sku"].upper()], date=r["date"],
            defaults=dict(units_demanded=int(r["units_demanded"]), is_demo=True))
        n += c
    print(f"Loaded {len(sm)} suppliers, {len(pm)} products, {n} new demand records.")

run()
