"""Management command to populate realistic demonstration data for SupplySage AI."""
from datetime import timedelta
from decimal import Decimal

import numpy as np
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from forecasting.models import DemandRecord
from inventory.models import InventoryActivity, Product
from suppliers.models import Supplier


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
        "name": "Nordic Industrial Alloys",
        "contact_person": "Soren Lindqvist",
        "email": "slindqvist@nordicalloys.example",
        "phone": "+46-8-555-0193",
        "location": "Gothenburg, Sweden",
        "average_delivery_time": 12,
        "reliability_score": Decimal("96.20"),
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
    {
        "name": "Meridian Bulk Chemicals",
        "contact_person": "Priya Nair",
        "email": "pnair@meridianchem.example",
        "phone": "+91-22-5550-0124",
        "location": "Mumbai, India",
        "average_delivery_time": 15,
        "reliability_score": Decimal("74.50"),
    },
    {
        "name": "Vanguard Safety & MRO",
        "contact_person": "Claire Beaumont",
        "email": "cbeaumont@vanguardmro.example",
        "phone": "+33-1-55-50-01-66",
        "location": "Lyon, France",
        "average_delivery_time": 9,
        "reliability_score": Decimal("86.40"),
    },
]

DEMO_PRODUCTS = [
    # High Risk / Low or Out of Stock
    ("Industrial Optical Sensor", "ELEC-101", "Electronics", 18, 45, "84.50", "9.50", "Pacific Rim Logistics & Parts", 18, 30, 0.015),
    ("Microcontroller Board V4", "ELEC-102", "Electronics", 0, 30, "42.00", "6.00", "Apex Precision Components", 7, 30, 0.010),
    ("High-Temp Silicone Sealant", "RAW-201", "Raw Materials", 25, 40, "19.75", "8.00", "Meridian Bulk Chemicals", 15, 30, 0.012),
    ("Servo Actuator Module", "MECH-301", "Mechanical Parts", 32, 50, "210.00", "7.50", "Pacific Rim Logistics & Parts", 18, 30, 0.008),
    ("Heavy-Duty Pallet Wrap Roll", "PKG-401", "Packaging", 14, 35, "28.00", "7.00", "Delta Packaging Systems", 5, 30, 0.005),

    # Medium Risk (watch / surge / supplier reliability)
    ("Brushless Cooling Fan 120mm", "ELEC-103", "Electronics", 95, 80, "24.50", "7.20", "Apex Precision Components", 7, 30, 0.018),
    ("CNC Aluminum Housing", "MECH-302", "Mechanical Parts", 140, 120, "65.00", "8.50", "Nordic Industrial Alloys", 12, 30, 0.004),
    ("Industrial Epoxy Resin 5L", "RAW-202", "Raw Materials", 85, 60, "54.00", "4.00", "Meridian Bulk Chemicals", 15, 30, 0.006),
    ("Thermal Label Roll (5000ct)", "PKG-402", "Packaging", 60, 65, "15.20", "6.50", "Delta Packaging Systems", 5, 8, 0.003),
    ("Cut-Resistant Work Gloves (Box)", "MRO-501", "Safety & MRO", 70, 55, "31.00", "4.80", "Vanguard Safety & MRO", 9, 8, 0.002),

    # Healthy Stock
    ("Stainless Steel Bearing 6204", "MECH-303", "Mechanical Parts", 680, 150, "11.40", "14.00", "Nordic Industrial Alloys", 12, 30, 0.002),
    ("Corrugated Shipping Box (L)", "PKG-403", "Packaging", 1250, 300, "2.85", "42.00", "Delta Packaging Systems", 5, 30, 0.003),
    ("24V Power Supply Unit", "ELEC-104", "Electronics", 310, 75, "58.00", "6.20", "Apex Precision Components", 7, 30, 0.001),
    ("Polymer Granules Grade-A (kg)", "RAW-203", "Raw Materials", 920, 200, "8.90", "22.00", "Meridian Bulk Chemicals", 15, 30, 0.001),
    ("Safety Goggles Anti-Fog", "MRO-502", "Safety & MRO", 440, 80, "14.50", "7.00", "Vanguard Safety & MRO", 9, 8, 0.001),
    ("Hydraulic Pressure Valve", "MECH-304", "Mechanical Parts", 215, 60, "135.00", "4.50", "Nordic Industrial Alloys", 12, 0, 0.0),

    # Excess / Slow-moving Stock + No demand records to demonstrate edge states
    ("Legacy Copper Busbar", "ELEC-105", "Electronics", 980, 40, "34.00", "3.20", "Apex Precision Components", 7, 0, 0.0),
    ("Cleanroom Spill Kit", "MRO-503", "Safety & MRO", 240, 25, "76.00", "1.50", "Vanguard Safety & MRO", 9, 0, 0.0),
]


class Command(BaseCommand):
    help = "Populate SupplySage AI with realistic demonstration suppliers, products, and demand history."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Remove existing demonstration records (is_demo=True) before seeding.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        if options["reset"]:
            DemandRecord.objects.filter(is_demo=True).delete()
            InventoryActivity.objects.filter(product__is_demo=True).delete()
            Product.objects.filter(is_demo=True).delete()
            Supplier.objects.filter(is_demo=True).delete()
            self.stdout.write(self.style.WARNING("Cleared previous demonstration records."))

        supplier_map = {}
        suppliers_created = 0
        for s_data in DEMO_SUPPLIERS:
            supplier, created = Supplier.objects.get_or_create(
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

            if history_days > 0:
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
