from django.contrib import admin

from .models import Shipment


@admin.register(Shipment)
class ShipmentAdmin(admin.ModelAdmin):
    list_display = ("reference", "purchase_order", "supplier", "status", "expected_arrival_date", "delay_days")
    list_filter = ("status", "supplier")
    search_fields = ("reference", "purchase_order__po_number", "carrier")
