from django.core.management.base import BaseCommand

from inventory.models import Product

# Demo SKU -> simple name shown in the app
SIMPLE_NAMES = {
    "DEMO-ELEC-103": "Power Supply",
    "DEMO-ELEC-102": "Cooling Fan",
    "DEMO-PKG-201": "Shipping Box",
    "DEMO-PKG-202": "Pallet Wrap",
    "DEMO-ELEC-101": "Sensor",
}


class Command(BaseCommand):
    help = "Rename the demo products to simple names (matched by SKU)."

    def handle(self, *args, **options):
        changed = 0
        for sku, name in SIMPLE_NAMES.items():
            changed += Product.objects.filter(sku=sku).update(name=name)
        self.stdout.write(self.style.SUCCESS(f"Renamed {changed} demo product(s)."))
