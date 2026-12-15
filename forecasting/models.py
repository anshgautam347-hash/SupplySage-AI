from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from inventory.models import Product


class DemandRecord(models.Model):
    """Historical daily unit demand for a specific product."""

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="demand_records",
    )
    date = models.DateField(db_index=True)
    units_demanded = models.PositiveIntegerField(
        validators=[MinValueValidator(0)],
    )
    is_demo = models.BooleanField(
        default=False,
        help_text="Indicates whether this demand record is demonstration data.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date"]
        constraints = [
            models.UniqueConstraint(
                fields=["product", "date"],
                name="unique_product_demand_date",
            ),
            models.CheckConstraint(
                condition=Q(units_demanded__gte=0),
                name="demand_record_units_gte_0",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.product.sku} | {self.date}: {self.units_demanded}"
