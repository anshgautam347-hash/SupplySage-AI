from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q


class Supplier(models.Model):
    """Represents a supply chain vendor and its baseline delivery performance."""

    workspace = models.ForeignKey(
        "workspaces.Workspace",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="suppliers",
        help_text="Workspace owning this supplier record (null indicates legacy/demo data).",
    )
    name = models.CharField(max_length=150)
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
            models.UniqueConstraint(
                fields=["workspace", "name"],
                name="unique_supplier_name_per_workspace",
            ),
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


class SupplierDeliveryRecord(models.Model):
    """Actual historical delivery record tied to a supplier and purchase order."""

    STATUS_ON_TIME = "ON_TIME"
    STATUS_LATE = "LATE"
    STATUS_PARTIAL = "PARTIAL"
    STATUS_REJECTED = "REJECTED"

    STATUS_CHOICES = [
        (STATUS_ON_TIME, "On Time"),
        (STATUS_LATE, "Late"),
        (STATUS_PARTIAL, "Partial"),
        (STATUS_REJECTED, "Rejected / Quality Issue"),
    ]

    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.CASCADE,
        related_name="delivery_records",
    )
    purchase_order_ref = models.CharField(max_length=64, blank=True, db_index=True)
    product_sku = models.CharField(max_length=64, db_index=True)
    product_name = models.CharField(max_length=180, blank=True)
    ordered_quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    received_quantity = models.PositiveIntegerField(default=0)
    rejected_quantity = models.PositiveIntegerField(default=0)
    promised_delivery_date = models.DateField()
    actual_delivery_date = models.DateField(null=True, blank=True)
    delivery_status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default=STATUS_ON_TIME
    )
    notes = models.CharField(max_length=255, blank=True)
    is_demo = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-promised_delivery_date", "-created_at"]

    def __str__(self) -> str:
        return f"{self.supplier.name} | {self.product_sku} ({self.purchase_order_ref or 'N/A'})"

    @property
    def delay_days(self) -> int:
        if not self.actual_delivery_date:
            return 0
        return (self.actual_delivery_date - self.promised_delivery_date).days

    @property
    def is_on_time(self) -> bool:
        return self.actual_delivery_date is not None and self.actual_delivery_date <= self.promised_delivery_date

    @property
    def is_complete(self) -> bool:
        return self.received_quantity >= self.ordered_quantity
