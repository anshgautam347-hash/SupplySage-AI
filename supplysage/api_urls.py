"""REST API v1 URL routing for SupplySage AI."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from forecasting.api import product_forecast_api
from inventory.api import ProductViewSet
from risk_management.api import risk_overview_api
from simulation.api import run_simulation_api
from suppliers.api import SupplierViewSet

router = DefaultRouter()
router.register(r"products", ProductViewSet, basename="api-products")
router.register(r"suppliers", SupplierViewSet, basename="api-suppliers")

urlpatterns = [
    path("", include(router.urls)),
    path("forecasting/<int:product_id>/", product_forecast_api, name="api-forecast-detail"),
    path("risk/", risk_overview_api, name="api-risk-overview"),
    path("simulation/run/", run_simulation_api, name="api-simulation-run"),
]
