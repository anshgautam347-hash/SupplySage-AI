from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from inventory.models import Product
from suppliers.models import Supplier


class PurchaseOrder(models.Model):
    """Manager-approved purchase order supporting partial goods receipt."""

    STATUS_DRAFT = "DRAFT"
    STATUS_PENDING_APPROVAL = "PENDING_APPROVAL"
    STATUS_APPROVED = "APPROVED"
    STATUS_SENT = "SENT"
    STATUS_PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED"
    STATUS_RECEIVED = "RECEIVED"
    STATUS_CANCELLED = "CANCELLED"

    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_PENDING_APPROVAL, "Pending Approval"),
        (STATUS_APPROVED, "Approved"),
        (STATUS_SENT, "Sent to Supplier"),
        (STATUS_PARTIALLY_RECEIVED, "Partially Received"),
        (STATUS_RECEIVED, "Received"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    workspace = models.ForeignKey(
        "workspaces.Workspace",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="purchase_orders",
    )
    po_number = models.CharField(max_length=40, unique=True, db_index=True)
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name="purchase_orders",
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.PROTECT,
        related_name="purchase_orders",
    )
    ordered_quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    received_quantity = models.PositiveIntegerField(default=0)
    unit_cost = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    total_cost = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    status = models.CharField(
        max_length=24, choices=STATUS_CHOICES, default=STATUS_DRAFT, db_index=True
    )
    expected_delivery_date = models.DateField(null=True, blank=True)
    actual_delivery_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_purchase_orders",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="approved_purchase_orders",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    is_demo = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(ordered_quantity__gte=1),
                name="po_ordered_qty_gte_1",
            ),
            models.CheckConstraint(
                condition=Q(unit_cost__gte=0),
                name="po_unit_cost_gte_0",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.po_number} — {self.product.sku} ({self.ordered_quantity} units)"

    def save(self, *args, **kwargs):
        self.total_cost = Decimal(self.ordered_quantity) * self.unit_cost
        super().save(*args, **kwargs)

    @property
    def outstanding_quantity(self) -> int:
        return max(0, self.ordered_quantity - self.received_quantity)

    @property
    def status_badge(self) -> str:
        return {
            self.STATUS_DRAFT: "neutral",
            self.STATUS_PENDING_APPROVAL: "warning",
            self.STATUS_APPROVED: "info",
            self.STATUS_SENT: "info",
            self.STATUS_PARTIALLY_RECEIVED: "warning",
            self.STATUS_RECEIVED: "success",
            self.STATUS_CANCELLED: "danger",
        }.get(self.status, "neutral")


class GoodsReceipt(models.Model):
    """Records a full or partial delivery against a purchase order (prevents duplicate processing)."""

    purchase_order = models.ForeignKey(
        PurchaseOrder,
        on_delete=models.CASCADE,
        related_name="receipts",
    )
    receipt_reference = models.CharField(max_length=64, unique=True, db_index=True)
    quantity_received = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    rejected_quantity = models.PositiveIntegerField(default=0)
    received_date = models.DateField()
    notes = models.CharField(max_length=255, blank=True)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_date", "-created_at"]

    def __str__(self) -> str:
        return f"{self.receipt_reference}: {self.quantity_received} units for {self.purchase_order.po_number}"
