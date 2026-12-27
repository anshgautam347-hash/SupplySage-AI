from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.shortcuts import render

from dashboard.services import group_recommendations
from workspaces.services import get_user_workspace

from .services import (
    HEURISTIC_DISCLAIMER,
    assess_all_products,
    build_risk_overview_chart,
    generate_recommendations,
    summarize_risk_counts,
)


@login_required
def risk_analysis(request):
    """Display searchable, paginated inventory risk classifications scoped to user's workspace."""
    workspace = get_user_workspace(request.user)
    selected_level = request.GET.get("level", "").strip()
    query = request.GET.get("q", "").strip()

    all_assessments = assess_all_products(workspace=workspace)
    counts = summarize_risk_counts(all_assessments)
    all_recommendations = generate_recommendations(all_assessments, limit=50)
    recommendation_groups = group_recommendations(all_recommendations, limit=6)

    filtered_assessments = all_assessments
    if selected_level in ("High", "Medium", "Low"):
        filtered_assessments = [a for a in filtered_assessments if a.risk_level == selected_level]
    if query:
        q_lower = query.lower()
        filtered_assessments = [
            a
            for a in filtered_assessments
            if q_lower in a.product.name.lower()
            or q_lower in a.product.sku.lower()
            or q_lower in a.product.supplier.name.lower()
            or q_lower in a.product.category.lower()
        ]

    immediate_attention_count = counts.get("High", 0)
    paginator = Paginator(filtered_assessments, 12)
    page_obj = paginator.get_page(request.GET.get("page"))

    query_params = request.GET.copy()
    query_params.pop("page", None)
    base_querystring = query_params.urlencode()

    chart_div = build_risk_overview_chart(counts) if all_assessments else None

    return render(
        request,
        "risk_management/risk_analysis.html",
        {
            "assessments": page_obj,
            "page_obj": page_obj,
            "filtered_count": len(filtered_assessments),
            "counts": counts,
            "immediate_attention_count": immediate_attention_count,
            "total_assessed": len(all_assessments),
            "selected_level": selected_level,
            "query": query,
            "recommendations": all_recommendations,
            "recommendation_groups": recommendation_groups,
            "base_querystring": base_querystring,
            "chart_div": chart_div,
            "disclaimer": HEURISTIC_DISCLAIMER,
            "active_nav": "risk",
        },
    )
