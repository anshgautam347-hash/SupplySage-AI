"""Rule-based inventory risk detection and explainable recommendation services."""
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import plotly.graph_objects as go
from plotly.offline import plot as plotly_plot

from forecasting.services import generate_demand_forecast
from inventory.models import Product

HEURISTIC_DISCLAIMER = (
    "Risk levels are rule-based operational heuristics derived from current stock, "
    "reorder thresholds, lead times, and demand estimates — not statistically validated probabilities."
)


@dataclass
class RiskAssessment:
    """Risk classification and transparent explanation for a single product."""

    product: Product
    risk_level: str  # "High", "Medium", "Low"
    days_of_inventory_remaining: Optional[float]
    effective_daily_demand: float
    forecast_7d_total: Optional[float]
    forecast_daily_avg: Optional[float]
    lead_time_demand: float
    explanation: str
    suggested_actions: List[str] = field(default_factory=list)
    is_excess_stock: bool = False

    @property
    def badge_class(self) -> str:
        return {"High": "danger", "Medium": "warning", "Low": "success"}.get(
            self.risk_level, "secondary"
        )


@dataclass
class Recommendation:
    """Data-grounded decision-support recommendation (non-autonomous)."""

    title: str
    category: str
    priority: str  # "High", "Medium", "Low"
    product_id: int
    product_name: str
    sku: str
    rationale: str
    suggested_action: str

    @property
    def badge_class(self) -> str:
        return {"High": "danger", "Medium": "warning", "Low": "info"}.get(
            self.priority, "secondary"
        )


def assess_product_risk(product: Product) -> RiskAssessment:
    """
    Evaluate a product's stockout and supply risk using deterministic heuristic rules.
    Combines current stock, reorder level, supplier lead time, average daily demand,
    and 7-day forecasted demand when historical records exist.
    """
    forecast = generate_demand_forecast(product, horizon_days=7, prefer_ml=True)
    avg_demand = float(product.average_daily_demand)
    forecast_7d_total: Optional[float] = None
    forecast_daily_avg: Optional[float] = None

    if forecast.has_sufficient_data:
        forecast_7d_total = forecast.forecast_7d_total
        forecast_daily_avg = forecast.forecast_daily_avg
        effective_daily_demand = round(max(avg_demand, forecast_daily_avg), 2)
    else:
        effective_daily_demand = round(avg_demand, 2)

    lead_time = int(product.supplier_lead_time_days)
    lead_time_demand = round(effective_daily_demand * lead_time, 1)

    if effective_daily_demand > 0:
        days_remaining: Optional[float] = round(product.current_stock / effective_daily_demand, 1)
    else:
        days_remaining = None

    reasons: List[str] = []
    actions: List[str] = []
    risk_level = "Low"
    is_excess = False

    supplier_reliability = float(product.supplier.reliability_score)

    # Rule evaluation (High -> Medium -> Low)
    if product.current_stock == 0:
        risk_level = "High"
        reasons.append("Current stock is 0 units (immediate stockout).")
        actions.append("Review emergency replenishment options with the supplier immediately.")
    elif days_remaining is not None and days_remaining <= lead_time:
        risk_level = "High"
        reasons.append(
            f"Estimated {days_remaining} days of inventory remaining is at or below the "
            f"{lead_time}-day supplier lead time."
        )
        actions.append(
            f"Evaluate placing a manual replenishment review before stock depletes in ~{days_remaining} days."
        )
    elif product.current_stock <= product.reorder_level and (
        days_remaining is not None and days_remaining <= lead_time * 1.25
    ):
        risk_level = "High"
        reasons.append(
            f"Stock ({product.current_stock} units) is at or below reorder level ({product.reorder_level}) "
            f"with only {days_remaining} days of cover against a {lead_time}-day lead time."
        )
        actions.append("Prioritize reorder quantity review and confirm supplier delivery capacity.")

    if risk_level != "High":
        medium_triggers: List[str] = []
        if product.current_stock <= product.reorder_level:
            medium_triggers.append(
                f"current stock ({product.current_stock}) is at or below the reorder level ({product.reorder_level})"
            )
        if days_remaining is not None and days_remaining <= lead_time * 2.0:
            medium_triggers.append(
                f"estimated {days_remaining} days remaining provides less than 2x lead-time buffer ({lead_time} days)"
            )
        if (
            forecast_daily_avg is not None
            and avg_demand > 0
            and forecast_daily_avg >= avg_demand * 1.20
        ):
            medium_triggers.append(
                f"7-day forecasted daily demand ({forecast_daily_avg}/day) exceeds baseline average ({avg_demand}/day) by >=20%"
            )
        if supplier_reliability < 80.0 and (
            days_remaining is not None and days_remaining <= lead_time * 2.5
        ):
            medium_triggers.append(
                f"supplier reliability score ({supplier_reliability}%) is below 80% with moderate stock buffer"
            )

        if medium_triggers:
            risk_level = "Medium"
            reasons.append("Watch conditions detected: " + "; ".join(medium_triggers) + ".")
            actions.append("Monitor daily consumption closely and verify safety-stock buffer.")
            if supplier_reliability < 80.0:
                actions.append(
                    f"Consider qualifying an alternate supplier alongside {product.supplier.name}."
                )

    if risk_level == "Low":
        if days_remaining is not None and days_remaining > 90:
            is_excess = True
            reasons.append(
                f"Stock covers ~{days_remaining} days of demand (over 90 days), indicating potential excess inventory."
            )
            actions.append("Review holding costs and consider pausing new replenishment reviews.")
        elif days_remaining is None:
            reasons.append(
                "Zero daily demand recorded; no immediate depletion detected under current inputs."
            )
            actions.append("Verify whether demand rate needs updating or stock is slow-moving.")
        else:
            reasons.append(
                f"Estimated {days_remaining} days of inventory remaining comfortably covers the "
                f"{lead_time}-day supplier lead time and exceeds the {product.reorder_level}-unit reorder threshold."
            )
            actions.append("Maintain routine monitoring cadence.")

    if lead_time_demand > product.reorder_level and effective_daily_demand > 0:
        actions.append(
            f"Consider raising reorder level (currently {product.reorder_level}) toward lead-time demand (~{int(round(lead_time_demand))} units)."
        )

    return RiskAssessment(
        product=product,
        risk_level=risk_level,
        days_of_inventory_remaining=days_remaining,
        effective_daily_demand=effective_daily_demand,
        forecast_7d_total=forecast_7d_total,
        forecast_daily_avg=forecast_daily_avg,
        lead_time_demand=lead_time_demand,
        explanation=" ".join(reasons),
        suggested_actions=actions,
        is_excess_stock=is_excess,
    )


def assess_all_products(products=None) -> List[RiskAssessment]:
    """Run risk assessments across all products ordered by severity."""
    if products is None:
        products = Product.objects.select_related("supplier").all()
    severity_rank = {"High": 0, "Medium": 1, "Low": 2}
    assessments = [assess_product_risk(p) for p in products]
    assessments.sort(
        key=lambda a: (
            severity_rank.get(a.risk_level, 3),
            a.days_of_inventory_remaining if a.days_of_inventory_remaining is not None else 99999.0,
        )
    )
    return assessments


def summarize_risk_counts(assessments: List[RiskAssessment]) -> Dict[str, int]:
    """Count products per risk category."""
    counts = {"High": 0, "Medium": 0, "Low": 0, "Excess": 0}
    for item in assessments:
        counts[item.risk_level] = counts.get(item.risk_level, 0) + 1
        if item.is_excess_stock:
            counts["Excess"] += 1
    return counts


def generate_recommendations(assessments: List[RiskAssessment], limit: int = 10) -> List[Recommendation]:
    """Generate explainable, non-autonomous recommendations from risk and forecast results."""
    recommendations: List[Recommendation] = []

    for item in assessments:
        p = item.product
        days_text = (
            f"{item.days_of_inventory_remaining} days"
            if item.days_of_inventory_remaining is not None
            else "N/A (0 demand)"
        )

        if item.risk_level == "High":
            recommendations.append(
                Recommendation(
                    title=f"Investigate imminent stockout risk for {p.name}",
                    category="Stockout Prevention",
                    priority="High",
                    product_id=p.id,
                    product_name=p.name,
                    sku=p.sku,
                    rationale=(
                        f"Current stock is {p.current_stock} units with estimated cover of {days_text}, "
                        f"compared to a {p.supplier_lead_time_days}-day lead time from {p.supplier.name}."
                    ),
                    suggested_action=(
                        "Review reorder quantities with purchasing lead and evaluate expedited or backup sourcing."
                    ),
                )
            )
        elif (
            item.forecast_daily_avg is not None
            and float(p.average_daily_demand) > 0
            and item.forecast_daily_avg >= float(p.average_daily_demand) * 1.20
        ):
            recommendations.append(
                Recommendation(
                    title=f"Review stock for rising demand on {p.name}",
                    category="Demand Surge",
                    priority="Medium",
                    product_id=p.id,
                    product_name=p.name,
                    sku=p.sku,
                    rationale=(
                        f"7-day forecasted daily demand ({item.forecast_daily_avg}/day) is >=20% above "
                        f"configured baseline ({p.average_daily_demand}/day)."
                    ),
                    suggested_action=(
                        "Review safety-stock targets and confirm whether the upward demand trend is sustained."
                    ),
                )
            )
        elif float(p.supplier.reliability_score) < 80.0 and item.risk_level == "Medium":
            recommendations.append(
                Recommendation(
                    title=f"Review supplier lead time & reliability for {p.name}",
                    category="Supplier Risk",
                    priority="Medium",
                    product_id=p.id,
                    product_name=p.name,
                    sku=p.sku,
                    rationale=(
                        f"Supplier {p.supplier.name} has a {p.supplier.reliability_score}% reliability score "
                        f"and {p.supplier_lead_time_days}-day lead time while stock cover is {days_text}."
                    ),
                    suggested_action=(
                        "Check alternative suppliers or negotiate tighter delivery SLA commitments."
                    ),
                )
            )
        elif item.lead_time_demand > p.reorder_level and item.effective_daily_demand > 0:
            recommendations.append(
                Recommendation(
                    title=f"Consider adjusting reorder level for {p.name}",
                    category="Threshold Calibration",
                    priority="Medium" if item.risk_level == "Medium" else "Low",
                    product_id=p.id,
                    product_name=p.name,
                    sku=p.sku,
                    rationale=(
                        f"Estimated demand during the {p.supplier_lead_time_days}-day lead time "
                        f"({int(round(item.lead_time_demand))} units) exceeds current reorder level ({p.reorder_level} units)."
                    ),
                    suggested_action=(
                        f"Review increasing reorder level above {int(round(item.lead_time_demand))} units to avoid lead-time gaps."
                    ),
                )
            )
        elif item.is_excess_stock:
            recommendations.append(
                Recommendation(
                    title=f"Evaluate excess inventory holding for {p.name}",
                    category="Capital Optimization",
                    priority="Low",
                    product_id=p.id,
                    product_name=p.name,
                    sku=p.sku,
                    rationale=(
                        f"Current stock ({p.current_stock} units, est. {days_text} of cover) exceeds 90 days of demand."
                    ),
                    suggested_action=(
                        "Review carrying costs and defer manual reorders until stock normalizes."
                    ),
                )
            )

    priority_rank = {"High": 0, "Medium": 1, "Low": 2}
    recommendations.sort(key=lambda r: priority_rank.get(r.priority, 3))
    return recommendations[:limit]


def build_risk_overview_chart(counts: Dict[str, int]) -> str:
    """Create a Plotly horizontal/vertical bar chart for risk distribution."""
    labels = ["High Risk", "Medium Risk", "Low Risk"]
    values = [counts.get("High", 0), counts.get("Medium", 0), counts.get("Low", 0)]
    colors = ["#dc2626", "#f59e0b", "#16a34a"]

    fig = go.Figure(
        data=[
            go.Bar(
                x=labels,
                y=values,
                marker_color=colors,
                text=values,
                textposition="auto",
            )
        ]
    )
    fig.update_layout(
        title="Inventory Risk Classification Overview",
        yaxis_title="Number of Products",
        template="plotly_white",
        margin={"l": 40, "r": 20, "t": 55, "b": 40},
        height=320,
    )
    fig.update_yaxes(dtick=1, rangemode="tozero")
    return plotly_plot(fig, output_type="div", include_plotlyjs=False)
