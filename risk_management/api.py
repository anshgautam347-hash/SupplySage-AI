from dataclasses import asdict

from django.shortcuts import get_object_or_404
from rest_framework import permissions, serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from inventory.models import Product
from simulation.monte_carlo import MAX_ITERATIONS, MIN_ITERATIONS
from workspaces.services import get_user_workspace

from .financial import analyze_financial_impact
from .services import (
    HEURISTIC_DISCLAIMER,
    assess_all_products,
    assess_product_risk,
    generate_enhanced_recommendations,
    generate_recommendations,
    summarize_risk_counts,
)


class FinancialImpactQuerySerializer(serializers.Serializer):
    """Query parameter validator for financial impact analysis."""

    product_id = serializers.IntegerField(min_value=1, required=False)
    demand_increase_pct = serializers.FloatField(
        default=25.0, min_value=-80.0, max_value=500.0, required=False
    )
    supplier_delay_days = serializers.IntegerField(
        default=5, min_value=0, max_value=180, required=False
    )
    duration_days = serializers.IntegerField(
        default=30, min_value=1, max_value=180, required=False
    )
    iterations = serializers.IntegerField(
        default=250, min_value=MIN_ITERATIONS, max_value=MAX_ITERATIONS, required=False
    )
    random_seed = serializers.IntegerField(default=42, min_value=0, required=False)


class EnhancedRecommendationsQuerySerializer(serializers.Serializer):
    """Query parameter validator for enhanced replenishment recommendations."""

    product_id = serializers.IntegerField(min_value=1, required=False)
    duration_days = serializers.IntegerField(
        default=30, min_value=1, max_value=180, required=False
    )
    iterations = serializers.IntegerField(
        default=250, min_value=MIN_ITERATIONS, max_value=MAX_ITERATIONS, required=False
    )
    random_seed = serializers.IntegerField(default=42, min_value=0, required=False)
    limit = serializers.IntegerField(default=25, min_value=1, max_value=100, required=False)


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def risk_overview_api(request):
    """Return risk assessments and explainable recommendations for user's workspace."""
    workspace = get_user_workspace(request.user)
    assessments = assess_all_products(workspace=workspace)
    counts = summarize_risk_counts(assessments)
    recs = generate_recommendations(assessments, limit=15)

    return Response(
        {
            "disclaimer": HEURISTIC_DISCLAIMER,
            "summary": counts,
            "assessments": [
                {
                    "product_id": a.product.id,
                    "sku": a.product.sku,
                    "product_name": a.product.name,
                    "risk_level": a.risk_level,
                    "current_stock": a.product.current_stock,
                    "reorder_level": a.product.reorder_level,
                    "days_of_inventory_remaining": a.days_of_inventory_remaining,
                    "effective_daily_demand": a.effective_daily_demand,
                    "forecast_7d_total": a.forecast_7d_total,
                    "explanation": a.explanation,
                    "suggested_actions": a.suggested_actions,
                }
                for a in assessments
            ],
            "recommendations": [
                {
                    "title": r.title,
                    "category": r.category,
                    "priority": r.priority,
                    "sku": r.sku,
                    "rationale": r.rationale,
                    "suggested_action": r.suggested_action,
                }
                for r in recs
            ],
        }
    )


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def enhanced_recommendations_api(request):
    """Return simulation-aware replenishment recommendations scoped to user's workspace."""
    workspace = get_user_workspace(request.user)
    serializer = EnhancedRecommendationsQuerySerializer(data=request.query_params)
    if not serializer.is_valid():
        return Response(
            {"detail": "Invalid recommendation query parameters.", "errors": serializer.errors},
            status=status.HTTP_400_BAD_REQUEST,
        )

    params = serializer.validated_data
    product_id = params.get("product_id")
    if product_id is not None:
        product = get_object_or_404(
            Product.objects.select_related("supplier").filter(workspace=workspace),
            pk=product_id,
        )
        assessments = [assess_product_risk(product)]
    else:
        assessments = assess_all_products(workspace=workspace)

    recs = generate_enhanced_recommendations(
        assessments,
        duration_days=params.get("duration_days", 30),
        iterations=params.get("iterations", 250),
        random_seed=params.get("random_seed", 42),
        limit=params.get("limit", 25),
    )

    return Response(
        {
            "disclaimer": HEURISTIC_DISCLAIMER,
            "count": len(recs),
            "simulation_window_days": params.get("duration_days", 30),
            "simulation_iterations": params.get("iterations", 250),
            "recommendations": [
                {
                    "action_type": r.action_type,
                    "title": r.title,
                    "category": r.category,
                    "priority": r.priority,
                    "product_id": r.product_id,
                    "sku": r.sku,
                    "product_name": r.product_name,
                    "reason": r.rationale,
                    "suggested_action": r.suggested_action,
                    "supporting_metrics": r.supporting_metrics,
                }
                for r in recs
            ],
        }
    )


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def financial_impact_api(request, product_id=None):
    """Return financial valuation and scenario exposure scoped to user's workspace."""
    workspace = get_user_workspace(request.user)
    serializer = FinancialImpactQuerySerializer(data=request.query_params)
    if not serializer.is_valid():
        return Response(
            {"detail": "Invalid financial impact query parameters.", "errors": serializer.errors},
            status=status.HTTP_400_BAD_REQUEST,
        )

    params = serializer.validated_data
    target_product_id = product_id if product_id is not None else params.get("product_id")
    target_product = None
    if target_product_id is not None:
        target_product = get_object_or_404(
            Product.objects.select_related("supplier").filter(workspace=workspace),
            pk=target_product_id,
        )

    impact = analyze_financial_impact(
        product=target_product,
        workspace=workspace,
        demand_increase_pct=params.get("demand_increase_pct", 25.0),
        supplier_delay_days=params.get("supplier_delay_days", 5),
        duration_days=params.get("duration_days", 30),
        iterations=params.get("iterations", 250),
        random_seed=params.get("random_seed", 42),
    )
    return Response(asdict(impact))
