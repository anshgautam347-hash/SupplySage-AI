from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q

from suppliers.models import Supplier


class Product(models.Model):
    """Tracked inventory item with stock, demand, and supplier lead time attributes."""

    workspace = models.ForeignKey(
        "workspaces.Workspace",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="products",
        help_text="Workspace owning this product record (null indicates legacy/demo data).",
    )
    name = models.CharField(max_length=180)
    sku = models.CharField(max_length=64, db_index=True)
    category = models.CharField(max_length=100, db_index=True)
    current_stock = models.PositiveIntegerField(
        default=0,
        validators=[MinValueValidator(0)],
    )
    reserved_stock = models.PositiveIntegerField(
        default=0,
        validators=[MinValueValidator(0)],
        help_text="Units allocated to pending orders/production and not available for new allocation.",
    )
    in_transit_stock = models.PositiveIntegerField(
        default=0,
        validators=[MinValueValidator(0)],
        help_text="Units on approved/dispatched purchase orders not yet received.",
    )
    reorder_level = models.PositiveIntegerField(
        default=10,
        validators=[MinValueValidator(0)],
    )
    unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    average_daily_demand = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name="products",
    )
    supplier_lead_time_days = models.PositiveIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(365)],
        help_text="Expected lead time in days for this product from its supplier.",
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
                fields=["workspace", "sku"],
                name="unique_product_sku_per_workspace",
            ),
            models.CheckConstraint(
                condition=Q(current_stock__gte=0),
                name="product_current_stock_gte_0",
            ),
            models.CheckConstraint(
                condition=Q(reorder_level__gte=0),
                name="product_reorder_level_gte_0",
            ),
            models.CheckConstraint(
                condition=Q(unit_price__gte=0),
                name="product_unit_price_gte_0",
            ),
            models.CheckConstraint(
                condition=Q(average_daily_demand__gte=0),
                name="product_avg_daily_demand_gte_0",
            ),
            models.CheckConstraint(
                condition=Q(supplier_lead_time_days__gte=1),
                name="product_lead_time_gte_1",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.sku})"

    def save(self, *args, **kwargs):
        if self.sku:
            self.sku = self.sku.strip().upper()
        if self.category:
            self.category = self.category.strip()
        super().save(*args, **kwargs)

    @property
    def available_stock(self) -> int:
        return max(0, self.current_stock - self.reserved_stock)

    @property
    def stock_value(self) -> Decimal:
        return Decimal(self.current_stock) * self.unit_price

    @property
    def is_low_stock(self) -> bool:
        return self.current_stock <= self.reorder_level

    @property
    def stock_status(self) -> str:
        if self.current_stock == 0:
            return "Out of Stock"
        if self.current_stock <= self.reorder_level:
            return "Low Stock"
        return "Healthy"

    @property
    def stock_status_badge(self) -> str:
        if self.current_stock == 0:
            return "danger"
        if self.current_stock <= self.reorder_level:
            return "warning"
        return "success"


class InventoryActivity(models.Model):
    """Audit log for inventory changes displayed on the dashboard and product detail page."""

    ACTION_CREATED = "CREATED"
    ACTION_UPDATED = "UPDATED"
    ACTION_STOCK_ADJUSTED = "STOCK_ADJUSTED"
    ACTION_DEMAND_LOGGED = "DEMAND_LOGGED"
    ACTION_SEEDED = "SEEDED"

    ACTION_CHOICES = [
        (ACTION_CREATED, "Product Created"),
        (ACTION_UPDATED, "Product Updated"),
        (ACTION_STOCK_ADJUSTED, "Stock Adjusted"),
        (ACTION_DEMAND_LOGGED, "Demand Logged"),
        (ACTION_SEEDED, "Demo Data Seeded"),
    ]

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="activities",
    )
    action = models.CharField(max_length=24, choices=ACTION_CHOICES)
    quantity_delta = models.IntegerField(default=0)
    stock_after = models.PositiveIntegerField(default=0)
    notes = models.CharField(max_length=255, blank=True)
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "Inventory activities"

    def __str__(self) -> str:
        return f"{self.product.sku} - {self.get_action_display()}"


class InventoryMovement(models.Model):
    """Auditable ledger of physical, reserved, and in-transit inventory movements."""

    TYPE_RECEIVED = "RECEIVED"
    TYPE_ISSUED = "ISSUED"
    TYPE_RESERVED = "RESERVED"
    TYPE_RELEASED = "RELEASED"
    TYPE_TRANSFERRED = "TRANSFERRED"
    TYPE_ADJUSTED = "ADJUSTED"

    MOVEMENT_CHOICES = [
        (TYPE_RECEIVED, "Stock Received"),
        (TYPE_ISSUED, "Stock Issued"),
        (TYPE_RESERVED, "Stock Reserved"),
        (TYPE_RELEASED, "Stock Released"),
        (TYPE_TRANSFERRED, "Stock Transferred"),
        (TYPE_ADJUSTED, "Stock Adjusted"),
    ]

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="movements",
    )
    movement_type = models.CharField(max_length=20, choices=MOVEMENT_CHOICES)
    quantity = models.IntegerField(help_text="Signed quantity delta applied to physical stock.")
    physical_stock_after = models.PositiveIntegerField(default=0)
    reference = models.CharField(max_length=100, blank=True, help_text="Related PO, receipt, or transfer reference.")
    reason = models.CharField(max_length=255, blank=True)
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.product.sku} | {self.movement_type} ({self.quantity:+d})"


class InventoryImportJob(models.Model):
    """Audit trail and downloadable error report for CSV/XLSX inventory imports."""

    MODE_SKIP = "skip"
    MODE_UPDATE = "update"
    MODE_CHOICES = [
        (MODE_SKIP, "Skip Duplicates"),
        (MODE_UPDATE, "Update Duplicates"),
    ]

    workspace = models.ForeignKey(
        "workspaces.Workspace",
        on_delete=models.CASCADE,
        related_name="import_jobs",
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
    )
    file_name = models.CharField(max_length=255)
    duplicate_mode = models.CharField(max_length=16, choices=MODE_CHOICES, default=MODE_SKIP)
    total_rows = models.PositiveIntegerField(default=0)
    created_count = models.PositiveIntegerField(default=0)
    updated_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    error_report_csv = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.file_name} ({self.created_count} created, {self.failed_count} failed)"
