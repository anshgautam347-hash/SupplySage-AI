from django.urls import path

from . import views

app_name = "alerts"

urlpatterns = [
    path("", views.alert_centre, name="centre"),
    path("scan/", views.scan_alerts, name="scan"),
    path("<int:pk>/acknowledge/", views.acknowledge_alert, name="acknowledge"),
    path("<int:pk>/whatsapp/", views.send_alert_whatsapp, name="whatsapp"),
    path("preferences/", views.notification_preferences, name="preferences"),
]
