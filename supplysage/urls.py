"""URL configuration for SupplySage AI."""
from django.contrib import admin
from django.urls import include, path

from dashboard.demo_tools import delete_demo_data, load_demo_data
from dashboard.demo_view import demo_login
from alerts.stock_ask import ask_stock
from alerts.whatsapp_inbound import whatsapp_inbound

urlpatterns = [
    path("alerts/ask/", ask_stock, name="ask_stock"),
    path("alerts/whatsapp/inbound/", whatsapp_inbound, name="whatsapp_inbound"),
    path("admin/", admin.site.urls),
    path("demo/", demo_login, name="demo"),
    path("demo/load/", load_demo_data, name="demo_load"),
    path("demo/delete/", delete_demo_data, name="demo_delete"),
    path("accounts/", include("django.contrib.auth.urls")),
    path("workspaces/", include("workspaces.urls")),
    path("", include("dashboard.urls")),
    path("inventory/", include("inventory.urls")),
    path("suppliers/", include("suppliers.urls")),
    path("forecasting/", include("forecasting.urls")),
    path("risk/", include("risk_management.urls")),
    path("simulation/", include("simulation.urls")),
    path("procurement/", include("procurement.urls")),
    path("logistics/", include("logistics.urls")),
    path("alerts/", include("alerts.urls")),
    path("api/v1/", include("supplysage.api_urls")),
    path("ai-copilot/", include("ai_copilot.urls")),
]
