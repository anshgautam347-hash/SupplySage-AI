from dataclasses import asdict

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.response import Response

from inventory.models import Product

from .services import generate_demand_forecast


@api_view(["GET"])
def product_forecast_api(request, product_id):
    """Return 7-day demand forecast payload for a given product."""
    product = get_object_or_404(Product, pk=product_id)
    prefer_ml = request.GET.get("model", "auto") != "moving_average"
    result = generate_demand_forecast(product, horizon_days=7, prefer_ml=prefer_ml)
    payload = asdict(result)
    payload["historical_dates"] = [d.isoformat() for d in result.historical_dates]
    payload["forecast_dates"] = [d.isoformat() for d in result.forecast_dates]
    return Response(payload)
