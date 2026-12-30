from django.urls import path

from . import views

app_name = "alerts"

urlpatterns = [
    path("", views.alert_centre, name="centre"),
    path("scan/", views.scan_alerts, name="scan"),
    path("<int:pk>/acknowledge/", views.acknowledge_alert, name="acknowledge"),
]
