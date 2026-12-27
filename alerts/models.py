from django.conf import settings
from django.db import models

from inventory.models import Product
from suppliers.models import Supplier


class Alert(models.Model):
    """Deduplicated operational supply-chain alert with read/acknowledge lifecycle."""

    SEVERITY_HIGH = "HIGH"
    SEVERITY_MEDIUM = "MEDIUM"
    SEVERITY_LOW = "LOW"

    SEVERITY_CHOICES = [
        (SEVERITY_HIGH, "High"),
        (SEVERITY_MEDIUM, "Medium"),
        (SEVERITY_LOW, "Low"),
    ]

    TYPE_CRITICAL_STOCK = "CRITICAL_STOCK"
    TYPE_PREDICTED_STOCKOUT = "PREDICTED_STOCKOUT"
    TYPE_SHIPMENT_DELAY = "SHIPMENT_DELAY"
    TYPE_SUPPLIER_RISK = "SUPPLIER_RISK"
    TYPE_EXCESS_INVENTORY = "EXCESS_INVENTORY"
    TYPE_APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    TYPE_SIMULATION_RISK = "SIMULATION_RISK"

    TYPE_CHOICES = [
        (TYPE_CRITICAL_STOCK, "Critical Stock Level"),
        (TYPE_PREDICTED_STOCKOUT, "Predicted Stockout"),
        (TYPE_SHIPMENT_DELAY, "Shipment Delay"),
        (TYPE_SUPPLIER_RISK, "Low Supplier Performance"),
        (TYPE_EXCESS_INVENTORY, "Excess Inventory"),
        (TYPE_APPROVAL_REQUIRED, "Procurement Approval Required"),
        (TYPE_SIMULATION_RISK, "High-Risk Simulation Outcome"),
    ]

    workspace = models.ForeignKey(
        "workspaces.Workspace",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="alerts",
    )
    title = models.CharField(max_length=200)
    alert_type = models.CharField(max_length=32, choices=TYPE_CHOICES, db_index=True)
    severity = models.CharField(max_length=12, choices=SEVERITY_CHOICES, default=SEVERITY_MEDIUM, db_index=True)
    product = models.ForeignKey(Product, null=True, blank=True, on_delete=models.SET_NULL, related_name="alerts")
    supplier = models.ForeignKey(Supplier, null=True, blank=True, on_delete=models.SET_NULL, related_name="alerts")
    description = models.TextField()
    supporting_metrics = models.JSONField(default=dict, blank=True)
    recommended_action = models.CharField(max_length=255, blank=True)
    dedupe_key = models.CharField(max_length=120, blank=True, db_index=True)
    is_read = models.BooleanField(default=False)
    is_acknowledged = models.BooleanField(default=False)
    acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="acknowledged_alerts",
    )
    responsible_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assigned_alerts",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"[{self.severity}] {self.title}"

    @property
    def severity_badge(self) -> str:
        return {
            self.SEVERITY_HIGH: "danger",
            self.SEVERITY_MEDIUM: "warning",
            self.SEVERITY_LOW: "info",
        }.get(self.severity, "neutral")


class NotificationPreference(models.Model):
    """Per-user WhatsApp opt-in and notification routing settings."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notification_preference",
    )
    whatsapp_phone = models.CharField(
        max_length=32, blank=True, help_text="E.164 format, e.g. +14155550100"
    )
    whatsapp_opt_in = models.BooleanField(
        default=False,
        help_text="Explicit recipient opt-in required for WhatsApp Business notifications.",
    )
    notify_critical_stock = models.BooleanField(default=True)
    notify_delayed_shipments = models.BooleanField(default=True)
    notify_approvals = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Preferences for {self.user.username}"


class WhatsAppMessageLog(models.Model):
    """Audit log for Meta WhatsApp Business Platform Cloud API deliveries."""

    STATUS_TEST_MODE = "TEST_MODE"
    STATUS_SENT = "SENT"
    STATUS_FAILED = "FAILED"
    STATUS_SKIPPED = "SKIPPED"

    STATUS_CHOICES = [
        (STATUS_TEST_MODE, "Test Mode (Not Sent)"),
        (STATUS_SENT, "Sent"),
        (STATUS_FAILED, "Failed"),
        (STATUS_SKIPPED, "Skipped (No Opt-In)"),
    ]

    alert = models.ForeignKey(Alert, null=True, blank=True, on_delete=models.SET_NULL, related_name="whatsapp_logs")
    recipient_phone = models.CharField(max_length=32)
    template_name = models.CharField(max_length=100, default="supplysage_alert")
    payload_summary = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    http_status = models.IntegerField(null=True, blank=True)
    error_message = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.recipient_phone} [{self.status}]"
