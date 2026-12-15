from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q


class Supplier(models.Model):
    """Represents a supply chain vendor and its baseline delivery performance."""

    name = models.CharField(max_length=150, unique=True)
    contact_person = models.CharField(max_length=120)
    email = models.EmailField()
    phone = models.CharField(max_length=40)
    location = models.CharField(max_length=150)
    average_delivery_time = models.PositiveIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(365)],
        help_text="Average delivery lead time in days.",
    )
    reliability_score = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("100.00"))],
        help_text="Operational reliability score (0 to 100).",
    )
    is_demo = models.BooleanField(
        default=False,
        help_text="Indicates whether this record was loaded as demonstration data.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.CheckConstraint(
                condition=Q(average_delivery_time__gte=1),
                name="supplier_delivery_time_gte_1",
            ),
            models.CheckConstraint(
                condition=Q(reliability_score__gte=0) & Q(reliability_score__lte=100),
                name="supplier_reliability_0_to_100",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def reliability_tier(self) -> str:
        score = float(self.reliability_score)
        if score >= 90:
            return "High"
        if score >= 75:
            return "Moderate"
        return "Watch"
