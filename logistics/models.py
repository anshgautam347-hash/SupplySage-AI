from django.db import models

from procurement.models import PurchaseOrder
from suppliers.models import Supplier


class Shipment(models.Model):
    """Tracks physical shipment lifecycle tied to a purchase order and supplier."""

    STATUS_PLANNED = "PLANNED"
    STATUS_DISPATCHED = "DISPATCHED"
    STATUS_IN_TRANSIT = "IN_TRANSIT"
    STATUS_DELAYED = "DELAYED"
    STATUS_OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    STATUS_DELIVERED = "DELIVERED"
    STATUS_CANCELLED = "CANCELLED"

    STATUS_CHOICES = [
        (STATUS_PLANNED, "Planned"),
        (STATUS_DISPATCHED, "Dispatched"),
        (STATUS_IN_TRANSIT, "In Transit"),
        (STATUS_DELAYED, "Delayed"),
        (STATUS_OUT_FOR_DELIVERY, "Out for Delivery"),
        (STATUS_DELIVERED, "Delivered"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    workspace = models.ForeignKey(
        "workspaces.Workspace",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="shipments",
    )
    reference = models.CharField(max_length=50, unique=True, db_index=True)
    purchase_order = models.ForeignKey(
        PurchaseOrder,
        on_delete=models.CASCADE,
        related_name="shipments",
    )
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name="shipments",
    )
    origin = models.CharField(max_length=150)
    destination = models.CharField(max_length=150)
    carrier = models.CharField(max_length=120, blank=True)
    dispatch_date = models.DateField(null=True, blank=True)
    expected_arrival_date = models.DateField()
    actual_arrival_date = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=24, choices=STATUS_CHOICES, default=STATUS_PLANNED, db_index=True
    )
    delay_days = models.IntegerField(default=0)
    selected_route = models.CharField(max_length=120, blank=True)
    notes = models.TextField(blank=True)
    is_demo = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["expected_arrival_date", "-created_at"]

    def __str__(self) -> str:
        return f"{self.reference} ({self.get_status_display()})"

    @property
    def status_badge(self) -> str:
        return {
            self.STATUS_PLANNED: "neutral",
            self.STATUS_DISPATCHED: "info",
            self.STATUS_IN_TRANSIT: "info",
            self.STATUS_DELAYED: "danger",
            self.STATUS_OUT_FOR_DELIVERY: "warning",
            self.STATUS_DELIVERED: "success",
            self.STATUS_CANCELLED: "neutral",
        }.get(self.status, "neutral")
