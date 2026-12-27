"""Dashboard analytics aggregation and Plotly visualization builders."""
from collections import defaultdict
from decimal import Decimal
from typing import Any, Dict, List, Optional

import plotly.graph_objects as go
from django.db.models import DecimalField, ExpressionWrapper, F, Sum
from plotly.offline import plot as plotly_plot

from forecasting.models import DemandRecord
from inventory.models import InventoryActivity, Product
from risk_management.services import (
    Recommendation,
    assess_all_products,
    generate_recommendations,
    summarize_risk_counts,
)
from suppliers.models import Supplier


def _two_line_label(text: str) -> str:
    """Split a long category name onto two short lines so axis labels never overlap."""
    words = str(text).split()
    if len(words) <= 1:
        return str(text)
    half = (len(words) + 1) // 2
    return " ".join(words[:half]) + "<br>" + " ".join(words[half:])


def build_inventory_distribution_chart(workspace=None) -> Optional[str]:
    """Build a compact Plotly bar chart of inventory units and value by category."""
    qs = Product.objects.all()
    if workspace is not None:
        qs = qs.filter(workspace=workspace)
    rows = list(
        qs.values("category")
        .annotate(
            total_units=Sum("current_stock"),
            total_value=Sum(
                ExpressionWrapper(
                    F("current_stock") * F("unit_price"),
                    output_field=DecimalField(max_digits=16, decimal_places=2),
                )
            ),
        )
        .order_by("-total_units")
    )
    if not rows:
        return None

    categories = [r["category"] for r in rows]
    units = [int(r["total_units"] or 0) for r in rows]
    values = [float(r["total_value"] or 0) for r in rows]

    fig = go.Figure(
        data=[
            go.Bar(
                x=[_two_line_label(c) for c in categories],
                y=units,
                marker_color="#1d4ed8",
                text=[f"{u:,}" for u in units],
                textposition="outside",
                customdata=values,
                hovertemplate="<b>%{x}</b><br>Units: %{y:,}<br>Est. Value: $%{customdata:,.0f}<extra></extra>",
            )
        ]
    )
    fig.update_layout(
        xaxis_title=None,
        yaxis_title="Units",
        template="plotly_white",
        font={"family": "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif", "size": 11, "color": "#475569"},
        margin={"l": 40, "r": 12, "t": 18, "b": 42},
        height=245,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )
    fig.update_yaxes(rangemode="tozero", gridcolor="#f1f5f9")
    fig.update_xaxes(tickangle=0, tickfont={"size": 11}, automargin=True)
    fig.update_layout(bargap=0.35)
    return plotly_plot(
        fig,
        output_type="div",
        include_plotlyjs=False,
        config={"displayModeBar": False, "responsive": True},
    )


def build_demand_trend_chart(workspace=None) -> Optional[str]:
    """Build a compact aggregated daily demand trend chart from DemandRecord rows."""
    qs = DemandRecord.objects.all()
    if workspace is not None:
        qs = qs.filter(product__workspace=workspace)
    rows = list(
        qs.values("date")
        .annotate(total_demand=Sum("units_demanded"))
        .order_by("date")
    )
    if not rows:
        return None

    dates = [r["date"].isoformat() for r in rows[-30:]]
    totals = [int(r["total_demand"] or 0) for r in rows[-30:]]

    fig = go.Figure(
        data=[
            go.Scatter(
                x=dates,
                y=totals,
                mode="lines+markers",
                name="Total Daily Demand",
                line={"color": "#1d4ed8", "width": 2},
                marker={"size": 4, "color": "#1d4ed8"},
                fill="tozeroy",
                fillcolor="rgba(29, 78, 216, 0.08)",
                hovertemplate="%{x}<br><b>%{y:,} units</b><extra></extra>",
            )
        ]
    )
    fig.update_layout(
        xaxis_title=None,
        yaxis_title="Units",
        template="plotly_white",
        font={"family": "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif", "size": 11, "color": "#475569"},
        margin={"l": 40, "r": 12, "t": 18, "b": 34},
        height=245,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        showlegend=False,
    )
    fig.update_yaxes(rangemode="tozero", gridcolor="#f1f5f9")
    fig.update_xaxes(gridcolor="#f8fafc")
    return plotly_plot(
        fig,
        output_type="div",
        include_plotlyjs=False,
        config={"displayModeBar": False, "responsive": True},
    )


def build_compact_risk_donut(counts: Dict[str, int]) -> Optional[str]:
    """Build a compact Plotly donut chart for risk classification."""
    values = [counts.get("High", 0), counts.get("Medium", 0), counts.get("Low", 0)]
    if sum(values) == 0:
        return None

    labels = ["High Risk", "Medium Risk", "Low Risk"]
    colors = ["#dc2626", "#d97706", "#059669"]

    fig = go.Figure(
        data=[
            go.Pie(
                labels=labels,
                values=values,
                hole=0.62,
                marker={"colors": colors, "line": {"color": "#ffffff", "width": 2}},
                textinfo="value",
                hovertemplate="<b>%{label}</b><br>%{value} SKUs (%{percent})<extra></extra>",
                sort=False,
            )
        ]
    )
    fig.update_layout(
        template="plotly_white",
        font={"family": "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif", "size": 11, "color": "#475569"},
        margin={"l": 10, "r": 10, "t": 14, "b": 28},
        height=245,
        legend={"orientation": "h", "yanchor": "top", "y": -0.04, "xanchor": "center", "x": 0.5},
        paper_bgcolor="rgba(0,0,0,0)",
    )
    return plotly_plot(
        fig,
        output_type="div",
        include_plotlyjs=False,
        config={"displayModeBar": False, "responsive": True},
    )


def group_recommendations(
    recommendations: List[Recommendation],
    limit: Optional[int] = 3,
) -> List[Dict[str, Any]]:
    """Group similar recommendations by category to avoid repetitive card lists."""
    priority_rank = {"High": 0, "Medium": 1, "Low": 2}
    grouped: Dict[str, List[Recommendation]] = defaultdict(list)
    for rec in recommendations:
        grouped[rec.category].append(rec)

    result: List[Dict[str, Any]] = []
    for category, items in grouped.items():
        items.sort(key=lambda r: priority_rank.get(r.priority, 3))
        top_priority = items[0].priority
        badge_class = {"High": "danger", "Medium": "warning", "Low": "info"}.get(
            top_priority, "secondary"
        )
        result.append(
            {
                "category": category,
                "issue_title": category,
                "severity": top_priority,
                "badge_class": badge_class,
                "affected_count": len(items),
                "suggested_action": items[0].suggested_action,
                "summary": (
                    items[0].rationale
                    if len(items) == 1
                    else f"{len(items)} SKU(s) share this operational signal. Expand to review each product."
                ),
                "items": items,
            }
        )

    result.sort(key=lambda g: (priority_rank.get(g["severity"], 3), -g["affected_count"]))
    return result[:limit] if limit is not None else result


def get_dashboard_context(workspace=None) -> Dict[str, Any]:
    """Compute compact dashboard KPIs, charts, alerts, and activity strictly from DB."""
    products_qs = Product.objects.select_related("supplier").all()
    suppliers_qs = Supplier.objects.all()
    activity_qs = InventoryActivity.objects.select_related("product", "performed_by").exclude(
        action=InventoryActivity.ACTION_SEEDED
    )
    if workspace is not None:
        products_qs = products_qs.filter(workspace=workspace)
        suppliers_qs = suppliers_qs.filter(workspace=workspace)
        activity_qs = activity_qs.filter(product__workspace=workspace)

    total_products = products_qs.count()
    total_suppliers = suppliers_qs.count()

    aggregates = products_qs.aggregate(
        total_units=Sum("current_stock"),
        estimated_value=Sum(
            ExpressionWrapper(
                F("current_stock") * F("unit_price"),
                output_field=DecimalField(max_digits=16, decimal_places=2),
            )
        ),
    )
    total_units = int(aggregates["total_units"] or 0)
    estimated_value = aggregates["estimated_value"] or Decimal("0.00")
    low_stock_count = products_qs.filter(current_stock__lte=F("reorder_level")).count()

    assessments = assess_all_products(products_qs)
    risk_counts = summarize_risk_counts(assessments)
    high_risk_count = risk_counts.get("High", 0)

    # Top 5 highest-priority attention products only
    attention_products = [a for a in assessments if a.risk_level in ("High", "Medium")][:5]

    # Grouped recommendations: top 3 most important groups
    all_recommendations = generate_recommendations(assessments, limit=50)
    recommendation_groups = group_recommendations(all_recommendations, limit=3)

    # 5 meaningful recent activities excluding demo-seeding events
    recent_activities = activity_qs[:5]

    inventory_chart = build_inventory_distribution_chart(workspace=workspace)
    demand_chart = build_demand_trend_chart(workspace=workspace)
    risk_chart = build_compact_risk_donut(risk_counts) if assessments else None

    return {
        "kpis": {
            "total_products": total_products,
            "total_units": total_units,
            "low_stock_products": low_stock_count,
            "high_risk_products": high_risk_count,
            "total_suppliers": total_suppliers,
            "estimated_inventory_value": estimated_value,
        },
        "risk_counts": risk_counts,
        "inventory_chart": inventory_chart,
        "demand_chart": demand_chart,
        "risk_chart": risk_chart,
        "attention_products": attention_products,
        "recommendations": all_recommendations[:6],
        "recommendation_groups": recommendation_groups,
        "recent_activities": recent_activities,
        "has_data": total_products > 0 or total_suppliers > 0,
    }
