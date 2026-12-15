from django.contrib import admin

from .models import DemandRecord


@admin.register(DemandRecord)
class DemandRecordAdmin(admin.ModelAdmin):
    list_display = ("product", "date", "units_demanded", "is_demo")
    list_filter = ("is_demo", "date", "product__category")
    search_fields = ("product__name", "product__sku")
