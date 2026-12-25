from django.contrib import admin

from .models import GoodsReceipt, PurchaseOrder


@admin.register(PurchaseOrder)
class PurchaseOrderAdmin(admin.ModelAdmin):
    list_display = ("po_number", "product", "supplier", "ordered_quantity", "received_quantity", "status", "expected_delivery_date")
    list_filter = ("status", "supplier")
    search_fields = ("po_number", "product__sku", "product__name")


@admin.register(GoodsReceipt)
class GoodsReceiptAdmin(admin.ModelAdmin):
    list_display = ("receipt_reference", "purchase_order", "quantity_received", "rejected_quantity", "received_date")
    search_fields = ("receipt_reference", "purchase_order__po_number")
