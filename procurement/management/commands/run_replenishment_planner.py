"""Scheduled management command to evaluate inventory and report replenishment needs."""
from django.core.management.base import BaseCommand

from procurement.services import build_replenishment_plan


class Command(BaseCommand):
    help = "Evaluate all products and print dynamic replenishment recommendations (never auto-orders)."

    def handle(self, *args, **options):
        plan = build_replenishment_plan()
        needing = [r for r in plan if r.needs_replenishment]
        self.stdout.write(f"Evaluated {len(plan)} product(s); {len(needing)} require replenishment review:")
        for item in needing:
            self.stdout.write(
                f"  - {item.product.sku} ({item.product.name}): "
                f"avail={item.available_stock}, in_transit={item.in_transit_stock}, "
                f"ROP={item.dynamic_reorder_point}, rec_qty={item.recommended_order_quantity}"
            )
