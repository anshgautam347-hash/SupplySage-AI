from django.contrib import admin

from .models import Supplier


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "contact_person",
        "location",
        "average_delivery_time",
        "reliability_score",
        "is_demo",
    )
    search_fields = ("name", "contact_person", "location", "email")
    list_filter = ("is_demo", "location")
