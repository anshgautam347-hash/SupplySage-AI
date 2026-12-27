"""Management command to populate simple demonstration data for SupplySage AI (5 products)."""
from datetime import timedelta
from decimal import Decimal

import numpy as np
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from forecasting.models import DemandRecord
from inventory.models import InventoryActivity, Product
from suppliers.models import Supplier
from workspaces.models import Workspace


DEMO_SUPPLIERS = [
    {
        "name": "Apex Precision Components",
        "contact_person": "Elena Vance",
        "email": "evance@apexcomponents.example",
        "phone": "+1-555-0142",
        "location": "Chicago, USA",
        "average_delivery_time": 7,
        "reliability_score": Decimal("94.50"),
    },
    {
        "name": "Pacific Rim Logistics & Parts",
        "contact_person": "Kenji Takahashi",
        "email": "ktakahashi@pacificrim.example",
        "phone": "+81-3-5550-0188",
        "location": "Osaka, Japan",
        "average_delivery_time": 18,
        "reliability_score": Decimal("88.00"),
    },
    {
        "name": "Delta Packaging Systems",
        "contact_person": "Marcus Holloway",
        "email": "mholloway@deltapack.example",
        "phone": "+1-555-0177",
        "location": "Dallas, USA",
        "average_delivery_time": 5,
        "reliability_score": Decimal("91.80"),
    },
]

# (name, sku, category, current_stock, reorder_level, unit_price, avg_daily_demand,
#  supplier_name, lead_time_days, history_days, trend_slope)
DEMO_PRODUCTS = [
    # Low stock: below reorder level
    ("Sensor", "ELEC-101", "Electronics", 18, 45, "84.50", "9.50",
     "Pacific Rim Logistics & Parts", 18, 30, 0.015),
    # Low stock: below reorder level
    ("Pallet Wrap", "PKG-401", "Packaging", 14, 35, "28.00", "7.00",
     "Delta Packaging Systems", 5, 30, 0.005),
    # Medium: close to reorder level
    ("Cooling Fan", "ELEC-103", "Electronics", 95, 80, "24.50", "7.20",
     "Apex Precision Components", 7, 30, 0.018),
    # Healthy stock
    ("Power Supply", "ELEC-104", "Electronics", 310, 75, "58.00", "6.20",
     "Apex Precision Components", 7, 30, 0.001),
    # Healthy stock
    ("Shipping Box", "PKG-403", "Packaging", 1250, 300, "2.85", "42.00",
     "Delta Packaging Systems", 5, 30, 0.003),
]


class Command(BaseCommand):
    help = "Populate SupplySage AI with 5 simple demonstration products, their suppliers, and demand history."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Remove existing demonstration records (is_demo=True) before seeding.",
        )
        parser.add_argument(
            "--workspace-id",
            type=int,
            default=None,
            dest="workspace_id",
            help="Attach the demonstration records to this workspace.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        workspace = None
        if options.get("workspace_id"):
            workspace = Workspace.objects.get(pk=options["workspace_id"])

        if options["reset"]:
            DemandRecord.objects.filter(is_demo=True, product__workspace=workspace).delete()
            InventoryActivity.objects.filter(product__is_demo=True, product__workspace=workspace).delete()
            Product.objects.filter(is_demo=True, workspace=workspace).delete()
            Supplier.objects.filter(is_demo=True, workspace=workspace).delete()
            self.stdout.write(self.style.WARNING("Cleared previous demonstration records."))

        supplier_map = {}
        suppliers_created = 0
        for s_data in DEMO_SUPPLIERS:
            supplier, created = Supplier.objects.get_or_create(
                workspace=workspace,
                name=s_data["name"],
                defaults={**s_data, "is_demo": True},
            )
            supplier_map[supplier.name] = supplier
            if created:
                suppliers_created += 1

        today = timezone.localdate()
        products_created = 0
        demand_created = 0

        for idx, item in enumerate(DEMO_PRODUCTS):
            (
                name,
                sku,
                category,
                stock,
                reorder,
                price,
                avg_demand,
                supplier_name,
                lead_time,
                history_days,
                trend_slope,
            ) = item

            product, created = Product.objects.get_or_create(
                workspace=workspace,
                sku=sku,
                defaults={
                    "name": name,
                    "category": category,
                    "current_stock": stock,
                    "reorder_level": reorder,
                    "unit_price": Decimal(price),
                    "average_daily_demand": Decimal(avg_demand),
                    "supplier": supplier_map[supplier_name],
                    "supplier_lead_time_days": lead_time,
                    "is_demo": True,
                },
            )
            if created:
                products_created += 1
                InventoryActivity.objects.create(
                    product=product,
                    action=InventoryActivity.ACTION_SEEDED,
                    quantity_delta=product.current_stock,
                    stock_after=product.current_stock,
                    notes="Demonstration baseline stock loaded.",
                )

            rng = np.random.default_rng(2026 + idx * 17)
            base = float(avg_demand)
            for offset in range(history_days, 0, -1):
                rec_date = today - timedelta(days=offset)
                day_step = history_days - offset
                trend = 1.0 + trend_slope * day_step
                weekday_boost = 1.15 if rec_date.weekday() in (1, 2, 3) else 0.88
                noise = float(rng.normal(0.0, max(0.8, base * 0.14)))
                units = max(0, int(round(base * trend * weekday_boost + noise)))
                _, d_created = DemandRecord.objects.get_or_create(
                    product=product,
                    date=rec_date,
                    defaults={"units_demanded": units, "is_demo": True},
                )
                if d_created:
                    demand_created += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Demo seed complete: {suppliers_created} supplier(s), "
                f"{products_created} product(s), and {demand_created} demand record(s) created."
            )
        )
