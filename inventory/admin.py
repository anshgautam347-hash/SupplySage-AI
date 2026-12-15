from django.contrib import admin

from .models import InventoryActivity, Product


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        "sku",
        "name",
        "category",
        "current_stock",
        "reorder_level",
        "unit_price",
        "average_daily_demand",
        "supplier",
        "supplier_lead_time_days",
        "is_demo",
    )
    search_fields = ("name", "sku", "category", "supplier__name")
    list_filter = ("category", "supplier", "is_demo")


@admin.register(InventoryActivity)
class InventoryActivityAdmin(admin.ModelAdmin):
    list_display = ("product", "action", "quantity_delta", "stock_after", "performed_by", "created_at")
    list_filter = ("action",)
    search_fields = ("product__name", "product__sku", "notes")
