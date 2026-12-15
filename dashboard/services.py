"""Dashboard analytics aggregation and Plotly visualization builders."""
from decimal import Decimal
from typing import Any, Dict, Optional

import plotly.graph_objects as go
from django.db.models import DecimalField, ExpressionWrapper, F, Sum
from plotly.offline import plot as plotly_plot

from forecasting.models import DemandRecord
from inventory.models import InventoryActivity, Product
from risk_management.services import (
    assess_all_products,
    build_risk_overview_chart,
    generate_recommendations,
    summarize_risk_counts,
)
from suppliers.models import Supplier


def build_inventory_distribution_chart() -> Optional[str]:
    """Build a Plotly bar chart of inventory units and value by category."""
    rows = list(
        Product.objects.values("category")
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
                x=categories,
                y=units,
                marker_color="#0f2c59",
                text=[f"{u:,} units<br>${v:,.0f}" for u, v in zip(units, values)],
                textposition="auto",
                hovertemplate="<b>%{x}</b><br>Units: %{y:,}<extra></extra>",
            )
        ]
    )
    fig.update_layout(
        title="Inventory Distribution by Category",
        xaxis_title="Category",
        yaxis_title="Stock Units",
        template="plotly_white",
        margin={"l": 45, "r": 20, "t": 55, "b": 45},
        height=320,
    )
    fig.update_yaxes(rangemode="tozero")
    return plotly_plot(fig, output_type="div", include_plotlyjs=False)


def build_demand_trend_chart() -> Optional[str]:
    """Build an aggregated daily demand trend chart from stored DemandRecord rows."""
    rows = list(
        DemandRecord.objects.values("date")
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
                line={"color": "#0ea5a4", "width": 2.5},
                marker={"size": 6, "color": "#0ea5a4"},
                fill="tozeroy",
                fillcolor="rgba(14, 165, 164, 0.12)",
            )
        ]
    )
    fig.update_layout(
        title="Aggregate Historical Demand Trend (Last 30 Recorded Days)",
        xaxis_title="Date",
        yaxis_title="Total Units Demanded",
        template="plotly_white",
        margin={"l": 45, "r": 20, "t": 55, "b": 45},
        height=320,
    )
    fig.update_yaxes(rangemode="tozero")
    return plotly_plot(fig, output_type="div", include_plotlyjs=False)


def get_dashboard_context() -> Dict[str, Any]:
    """Compute all dashboard KPIs, charts, risk alerts, and activity strictly from DB."""
    products_qs = Product.objects.select_related("supplier").all()
    total_products = products_qs.count()
    total_suppliers = Supplier.objects.count()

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

    attention_products = [a for a in assessments if a.risk_level in ("High", "Medium")][:8]
    recommendations = generate_recommendations(assessments, limit=6)
    recent_activities = InventoryActivity.objects.select_related("product", "performed_by")[:8]

    inventory_chart = build_inventory_distribution_chart()
    demand_chart = build_demand_trend_chart()
    risk_chart = build_risk_overview_chart(risk_counts) if assessments else None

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
        "recommendations": recommendations,
        "recent_activities": recent_activities,
        "has_data": total_products > 0 or total_suppliers > 0,
    }
