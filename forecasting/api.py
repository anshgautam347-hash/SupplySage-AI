from dataclasses import asdict

from django.shortcuts import get_object_or_404
from rest_framework import permissions, serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from inventory.models import Product
from workspaces.services import get_user_workspace

from .evaluation import MIN_TEST_DAYS, evaluate_product_forecasts
from .services import generate_demand_forecast


class ForecastEvaluationQuerySerializer(serializers.Serializer):
    """Query parameter validator for chronological forecast evaluation."""

    test_days = serializers.IntegerField(
        min_value=MIN_TEST_DAYS, max_value=90, required=False
    )
    window_days = serializers.IntegerField(
        default=7, min_value=1, max_value=60, required=False
    )


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def product_forecast_api(request, product_id):
    """Return 7-day demand forecast payload for a product inside user's workspace."""
    workspace = get_user_workspace(request.user)
    product = get_object_or_404(Product.objects.filter(workspace=workspace), pk=product_id)
    prefer_ml = request.GET.get("model", "auto") != "moving_average"
    result = generate_demand_forecast(product, horizon_days=7, prefer_ml=prefer_ml)
    payload = asdict(result)
    payload["historical_dates"] = [d.isoformat() for d in result.historical_dates]
    payload["forecast_dates"] = [d.isoformat() for d in result.forecast_dates]
    return Response(payload)


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def evaluate_forecast_api(request, product_id):
    """Evaluate Moving Average vs Ridge Regression chronologically via MAE and RMSE."""
    workspace = get_user_workspace(request.user)
    product = get_object_or_404(Product.objects.filter(workspace=workspace), pk=product_id)

    serializer = ForecastEvaluationQuerySerializer(data=request.query_params)
    if not serializer.is_valid():
        return Response(
            {"detail": "Invalid evaluation query parameters.", "errors": serializer.errors},
            status=status.HTTP_400_BAD_REQUEST,
        )

    params = serializer.validated_data
    result = evaluate_product_forecasts(
        product,
        test_days=params.get("test_days"),
        window_days=params.get("window_days", 7),
    )
    payload = asdict(result)
    payload["test_dates"] = [d.isoformat() for d in result.test_dates]
    return Response(payload)
