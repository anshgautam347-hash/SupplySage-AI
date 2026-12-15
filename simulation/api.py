from dataclasses import asdict

from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from inventory.models import Product

from .services import SimulationInput, run_product_simulation


@api_view(["POST"])
def run_simulation_api(request):
    """Run a deterministic scenario simulation via REST API."""
    product_id = request.data.get("product_id")
    if not product_id:
        return Response(
            {"detail": "product_id is required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    product = get_object_or_404(Product, pk=product_id)

    try:
        demand_pct = float(request.data.get("demand_increase_pct", 0.0))
        delay_days = int(request.data.get("supplier_delay_days", 0))
        duration_days = int(request.data.get("duration_days", 30))
    except (TypeError, ValueError):
        return Response(
            {"detail": "Numeric simulation parameters are invalid."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if duration_days < 1 or duration_days > 180 or delay_days < 0:
        return Response(
            {"detail": "duration_days must be 1..180 and supplier_delay_days >= 0."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    comp = run_product_simulation(
        product,
        SimulationInput(
            demand_increase_pct=demand_pct,
            supplier_delay_days=delay_days,
            duration_days=duration_days,
        ),
    )
    return Response(
        {
            "product_id": product.id,
            "sku": product.sku,
            "product_name": product.name,
            "inputs": asdict(comp.inputs),
            "baseline": asdict(comp.baseline),
            "scenario": asdict(comp.scenario),
            "delta_remaining_stock": comp.delta_remaining_stock,
            "delta_unmet_demand": comp.delta_unmet_demand,
            "delta_projected_demand": comp.delta_projected_demand,
            "assumptions": comp.assumptions,
            "disclaimer": comp.disclaimer,
        }
    )
