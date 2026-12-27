from dataclasses import asdict

from django.shortcuts import get_object_or_404
from rest_framework import permissions, serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from inventory.models import Product
from workspaces.services import get_user_workspace

from .monte_carlo import (
    DEFAULT_ITERATIONS,
    MAX_ITERATIONS,
    MIN_ITERATIONS,
    MonteCarloInput,
    run_monte_carlo_simulation,
)
from .services import SimulationInput, run_product_simulation
from .strategy import compare_inventory_strategies


class DeterministicSimulationSerializer(serializers.Serializer):
    """Input validator for deterministic what-if simulation."""

    product_id = serializers.IntegerField(min_value=1)
    demand_increase_pct = serializers.FloatField(
        default=0.0, min_value=-80.0, max_value=500.0
    )
    supplier_delay_days = serializers.IntegerField(
        default=0, min_value=0, max_value=180
    )
    duration_days = serializers.IntegerField(
        default=30, min_value=1, max_value=180
    )


class MonteCarloInputSerializer(DeterministicSimulationSerializer):
    """Input validator for stochastic Monte Carlo and strategy-comparison simulations."""

    iterations = serializers.IntegerField(
        default=DEFAULT_ITERATIONS,
        min_value=MIN_ITERATIONS,
        max_value=MAX_ITERATIONS,
    )
    random_seed = serializers.IntegerField(
        default=42, min_value=0, required=False, allow_null=True
    )


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def run_simulation_api(request):
    """Run a deterministic scenario simulation via REST API."""
    workspace = get_user_workspace(request.user)
    serializer = DeterministicSimulationSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(
            {"detail": "Invalid simulation parameters.", "errors": serializer.errors},
            status=status.HTTP_400_BAD_REQUEST,
        )

    data = serializer.validated_data
    product = get_object_or_404(Product.objects.filter(workspace=workspace), pk=data["product_id"])

    comp = run_product_simulation(
        product,
        SimulationInput(
            demand_increase_pct=data["demand_increase_pct"],
            supplier_delay_days=data["supplier_delay_days"],
            duration_days=data["duration_days"],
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


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def run_monte_carlo_api(request):
    """Run a stochastic Monte Carlo simulation via REST API."""
    workspace = get_user_workspace(request.user)
    serializer = MonteCarloInputSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(
            {"detail": "Invalid Monte Carlo parameters.", "errors": serializer.errors},
            status=status.HTTP_400_BAD_REQUEST,
        )

    data = serializer.validated_data
    product = get_object_or_404(Product.objects.filter(workspace=workspace), pk=data["product_id"])

    result = run_monte_carlo_simulation(
        product,
        MonteCarloInput(
            demand_increase_pct=data["demand_increase_pct"],
            supplier_delay_days=data["supplier_delay_days"],
            duration_days=data["duration_days"],
            iterations=data["iterations"],
            random_seed=data.get("random_seed", 42),
        ),
    )
    return Response(asdict(result))


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def run_strategy_comparison_api(request):
    """Compare Traditional vs SupplySage strategies under identical Monte Carlo runs."""
    workspace = get_user_workspace(request.user)
    serializer = MonteCarloInputSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(
            {"detail": "Invalid strategy comparison parameters.", "errors": serializer.errors},
            status=status.HTTP_400_BAD_REQUEST,
        )

    data = serializer.validated_data
    product = get_object_or_404(Product.objects.filter(workspace=workspace), pk=data["product_id"])

    comparison = compare_inventory_strategies(
        product,
        MonteCarloInput(
            demand_increase_pct=data["demand_increase_pct"],
            supplier_delay_days=data["supplier_delay_days"],
            duration_days=data["duration_days"],
            iterations=data["iterations"],
            random_seed=data.get("random_seed", 42),
        ),
    )
    return Response(asdict(comparison))
