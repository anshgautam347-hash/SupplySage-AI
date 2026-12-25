"""REST API v1 URL routing for SupplySage AI."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from alerts.api import AlertViewSet
from forecasting.api import evaluate_forecast_api, product_forecast_api
from inventory.api import ProductViewSet
from logistics.api import ShipmentViewSet
from procurement.api import PurchaseOrderViewSet
from risk_management.api import (
    enhanced_recommendations_api,
    financial_impact_api,
    risk_overview_api,
)
from simulation.api import (
    run_monte_carlo_api,
    run_simulation_api,
    run_strategy_comparison_api,
)
from suppliers.api import SupplierViewSet

router = DefaultRouter()
router.register(r"products", ProductViewSet, basename="api-products")
router.register(r"suppliers", SupplierViewSet, basename="api-suppliers")
router.register(r"purchase-orders", PurchaseOrderViewSet, basename="api-purchase-orders")
router.register(r"shipments", ShipmentViewSet, basename="api-shipments")
router.register(r"alerts", AlertViewSet, basename="api-alerts")

urlpatterns = [
    path("", include(router.urls)),
    path("forecasting/<int:product_id>/", product_forecast_api, name="api-forecast-detail"),
    path("forecasting/<int:product_id>/evaluate/", evaluate_forecast_api, name="api-forecast-evaluate"),
    path("risk/", risk_overview_api, name="api-risk-overview"),
    path("risk/recommendations/", enhanced_recommendations_api, name="api-risk-recommendations"),
    path("financial-impact/", financial_impact_api, name="api-financial-impact"),
    path("financial-impact/<int:product_id>/", financial_impact_api, name="api-financial-impact-product"),
    path("simulation/run/", run_simulation_api, name="api-simulation-run"),
    path("simulation/monte-carlo/", run_monte_carlo_api, name="api-simulation-monte-carlo"),
    path("simulation/strategy-comparison/", run_strategy_comparison_api, name="api-simulation-strategy-comparison"),
]
