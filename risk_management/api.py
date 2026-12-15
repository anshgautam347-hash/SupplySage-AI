from rest_framework.decorators import api_view
from rest_framework.response import Response

from .services import (
    HEURISTIC_DISCLAIMER,
    assess_all_products,
    generate_recommendations,
    summarize_risk_counts,
)


@api_view(["GET"])
def risk_overview_api(request):
    """Return risk assessments and explainable recommendations."""
    assessments = assess_all_products()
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
