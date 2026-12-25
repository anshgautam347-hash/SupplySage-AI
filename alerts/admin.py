from django.contrib import admin

from .models import Alert, NotificationPreference, WhatsAppMessageLog


@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = ("title", "alert_type", "severity", "is_read", "is_acknowledged", "created_at")
    list_filter = ("severity", "alert_type", "is_acknowledged")
    search_fields = ("title", "description", "dedupe_key")


@admin.register(NotificationPreference)
class NotificationPreferenceAdmin(admin.ModelAdmin):
    list_display = ("user", "whatsapp_phone", "whatsapp_opt_in", "updated_at")


@admin.register(WhatsAppMessageLog)
class WhatsAppMessageLogAdmin(admin.ModelAdmin):
    list_display = ("recipient_phone", "template_name", "status", "http_status", "created_at")
    list_filter = ("status",)
