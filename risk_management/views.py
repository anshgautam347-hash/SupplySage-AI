from django.shortcuts import render

from .services import (
    HEURISTIC_DISCLAIMER,
    assess_all_products,
    build_risk_overview_chart,
    generate_recommendations,
    summarize_risk_counts,
)


def risk_analysis(request):
    """Display inventory risk classifications, explanations, and recommendations."""
    selected_level = request.GET.get("level", "").strip()
    all_assessments = assess_all_products()
    counts = summarize_risk_counts(all_assessments)
    recommendations = generate_recommendations(all_assessments, limit=12)

    if selected_level in ("High", "Medium", "Low"):
        filtered_assessments = [a for a in all_assessments if a.risk_level == selected_level]
    else:
        filtered_assessments = all_assessments

    chart_div = build_risk_overview_chart(counts) if all_assessments else None

    return render(
        request,
        "risk_management/risk_analysis.html",
        {
            "assessments": filtered_assessments,
            "counts": counts,
            "total_assessed": len(all_assessments),
            "selected_level": selected_level,
            "recommendations": recommendations,
            "chart_div": chart_div,
            "disclaimer": HEURISTIC_DISCLAIMER,
            "active_nav": "risk",
        },
    )
