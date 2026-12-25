from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.index, name="index"),
    path("reports/", views.reports_index, name="reports"),
    path("reports/export/<slug:report_type>/", views.export_report_csv, name="export_report"),
    path("accounts/register/", views.register_view, name="register"),
]
