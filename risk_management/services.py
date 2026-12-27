"""Rule-based inventory risk detection and explainable recommendation services."""
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import numpy as np
import plotly.graph_objects as go
from plotly.offline import plot as plotly_plot

from forecasting.models import DemandRecord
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
    demand_std: float = 0.0
    demand_cv: float = 0.0
    contributing_factors: List[str] = field(default_factory=list)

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
    action_type: str = "Monitor Stock"
    supporting_metrics: Dict[str, Any] = field(default_factory=dict)

    @property
    def badge_class(self) -> str:
        return {"High": "danger", "Medium": "warning", "Low": "info"}.get(
            self.priority, "secondary"
        )


def assess_product_risk(
    product: Product,
    preloaded_records: Optional[List[tuple]] = None,
) -> RiskAssessment:
    """
    Evaluate a product's stockout and supply risk using deterministic heuristic rules.
    Combines current stock, reorder level, supplier lead time, average daily demand,
    historical demand variability, supplier reliability, and 7-day forecasted demand.
    """
    if preloaded_records is None:
        preloaded_records = list(
            DemandRecord.objects.filter(product=product)
            .order_by("date")
            .values_list("date", "units_demanded")
        )

    forecast = generate_demand_forecast(
        product,
        horizon_days=7,
        prefer_ml=True,
        preloaded_records=preloaded_records,
    )
    avg_demand = float(product.average_daily_demand)
    forecast_7d_total: Optional[float] = None
    forecast_daily_avg: Optional[float] = None

    demand_std = 0.0
    demand_cv = 0.0
    if len(preloaded_records) >= 3:
        vals = np.array([float(r[1]) for r in preloaded_records], dtype=float)
        mean_val = float(np.mean(vals))
        demand_std = round(float(np.std(vals, ddof=1)), 2)
        demand_cv = round(demand_std / mean_val, 4) if mean_val > 0 else 0.0

    if forecast.has_sufficient_data:
        forecast_7d_total = forecast.forecast_7d_total
        forecast_daily_avg = forecast.forecast_daily_avg
        effective_daily_demand = round(max(avg_demand, forecast_daily_avg), 2)
    else:
        effective_daily_demand = round(avg_demand, 2)

    lead_time = int(product.supplier_lead_time_days)
    lead_time_demand = round(effective_daily_demand * lead_time, 1)

    if effective_daily_demand > 0:
        days_remaining: Optional[float] = round(product.available_stock / effective_daily_demand, 1)
    else:
        days_remaining = None

    reasons: List[str] = []
    actions: List[str] = []
    contributing_factors: List[str] = []
    risk_level = "Low"
    is_excess = False

    supplier_reliability = float(product.supplier.reliability_score)

    if product.available_stock == 0:
        risk_level = "High"
        if product.current_stock > 0 and product.reserved_stock >= product.current_stock:
            reasons.append(f"All {product.current_stock} physical unit(s) are reserved (0 available).")
            contributing_factors.append("Zero unreserved inventory")
        else:
            reasons.append("Available stock is 0 units (immediate stockout).")
            contributing_factors.append("Zero on-hand inventory")
        actions.append("Review emergency replenishment options with the supplier immediately.")
    elif days_remaining is not None and days_remaining <= lead_time:
        risk_level = "High"
        reasons.append(
            f"Estimated {days_remaining} days of available inventory remaining ({product.available_stock} units) "
            f"is at or below the {lead_time}-day supplier lead time."
        )
        contributing_factors.append(f"Stock cover ({days_remaining}d) <= lead time ({lead_time}d)")
        actions.append(
            f"Evaluate placing a manual replenishment review before stock depletes in ~{days_remaining} days."
        )
    elif product.available_stock <= product.reorder_level and (
        days_remaining is not None and days_remaining <= lead_time * 1.25
    ):
        risk_level = "High"
        reasons.append(
            f"Stock ({product.current_stock} units) is at or below reorder level ({product.reorder_level}) "
            f"with only {days_remaining} days of cover against a {lead_time}-day lead time."
        )
        contributing_factors.append("Below reorder threshold with <1.25x lead-time cover")
        actions.append("Prioritize reorder quantity review and confirm supplier delivery capacity.")

    if demand_cv >= 0.30:
        contributing_factors.append(f"High demand variability (CV={demand_cv:.2f})")
    if supplier_reliability < 80.0:
        contributing_factors.append(f"Low supplier reliability ({supplier_reliability:.1f}%)")

    if risk_level != "High":
        medium_triggers: List[str] = []
        if product.current_stock <= product.reorder_level:
            medium_triggers.append(
                f"current stock ({product.current_stock}) is at or below the reorder level ({product.reorder_level})"
            )
            contributing_factors.append("At or below reorder level")
        if days_remaining is not None and days_remaining <= lead_time * 2.0:
            medium_triggers.append(
                f"estimated {days_remaining} days remaining provides less than 2x lead-time buffer ({lead_time} days)"
            )
            contributing_factors.append("Less than 2x lead-time buffer")
        if (
            forecast_daily_avg is not None
            and avg_demand > 0
            and forecast_daily_avg >= avg_demand * 1.20
        ):
            medium_triggers.append(
                f"7-day forecasted daily demand ({forecast_daily_avg}/day) exceeds baseline average ({avg_demand}/day) by >=20%"
            )
            contributing_factors.append("Forecasted demand surge (>=20%)")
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
            contributing_factors.append("Excess cover (>90 days)")
            actions.append("Review holding costs and consider pausing new replenishment reviews.")
        elif days_remaining is None:
            reasons.append(
                "Zero daily demand recorded; no immediate depletion detected under current inputs."
            )
            contributing_factors.append("Zero demand baseline")
            actions.append("Verify whether demand rate needs updating or stock is slow-moving.")
        else:
            reasons.append(
                f"Estimated {days_remaining} days of inventory remaining comfortably covers the "
                f"{lead_time}-day supplier lead time and exceeds the {product.reorder_level}-unit reorder threshold."
            )
            actions.append("Maintain routine monitoring cadence.")

    if lead_time_demand > product.reorder_level and effective_daily_demand > 0:
        contributing_factors.append(
            f"Lead-time demand (~{int(round(lead_time_demand))}) exceeds reorder level ({product.reorder_level})"
        )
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
        demand_std=demand_std,
        demand_cv=demand_cv,
        contributing_factors=contributing_factors,
    )


def assess_all_products(products=None, workspace=None) -> List[RiskAssessment]:
    """Run risk assessments across all products in a single demand-record query (no N+1)."""
    if products is None:
        qs = Product.objects.select_related("supplier").all()
        if workspace is not None:
            qs = qs.filter(workspace=workspace)
        products = list(qs)
    else:
        products = list(products)

    product_ids = [p.id for p in products]
    records_by_product: Dict[int, List[tuple]] = defaultdict(list)
    if product_ids:
        for prod_id, rec_date, units in (
            DemandRecord.objects.filter(product_id__in=product_ids)
            .order_by("date")
            .values_list("product_id", "date", "units_demanded")
        ):
            records_by_product[prod_id].append((rec_date, units))

    severity_rank = {"High": 0, "Medium": 1, "Low": 2}
    assessments = [
        assess_product_risk(p, preloaded_records=records_by_product[p.id])
        for p in products
    ]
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


def generate_enhanced_recommendations(
    assessments: Optional[List[RiskAssessment]] = None,
    *,
    duration_days: int = 30,
    iterations: int = 250,
    random_seed: int = 42,
    limit: int = 25,
) -> List[Recommendation]:
    """
    Generate simulation-aware, explainable replenishment recommendations using:
    current stock, forecasted demand, reorder level, supplier lead time,
    supplier reliability, product risk, and Monte Carlo simulation outcomes.
    """
    from simulation.monte_carlo import MonteCarloInput, run_monte_carlo_simulation

    if assessments is None:
        assessments = assess_all_products()

    recommendations: List[Recommendation] = []

    for item in assessments:
        p = item.product
        mc = run_monte_carlo_simulation(
            p,
            MonteCarloInput(
                demand_increase_pct=0.0,
                supplier_delay_days=0,
                duration_days=duration_days,
                iterations=iterations,
                random_seed=random_seed,
            ),
        )

        rel_score = (
            float(p.supplier.reliability_score)
            if getattr(p, "supplier", None) and p.supplier.reliability_score is not None
            else None
        )
        avg_demand = float(p.average_daily_demand)
        demand_cv = (
            round(mc.demand_info.base_daily_std / mc.demand_info.base_daily_mean, 4)
            if mc.demand_info.base_daily_mean > 0
            else 0.0
        )

        metrics: Dict[str, Any] = {
            "current_stock": p.current_stock,
            "reorder_level": p.reorder_level,
            "effective_daily_demand": item.effective_daily_demand,
            "configured_average_daily_demand": round(avg_demand, 2),
            "forecast_daily_avg": item.forecast_daily_avg,
            "forecast_7d_total": item.forecast_7d_total,
            "supplier_lead_time_days": p.supplier_lead_time_days,
            "supplier_reliability_score": rel_score,
            "risk_level": item.risk_level,
            "days_of_inventory_remaining": item.days_of_inventory_remaining,
            "demand_cv": demand_cv,
            "mc_stockout_probability": mc.stockout_probability,
            "mc_average_unmet_demand": mc.average_unmet_demand,
            "mc_estimated_unmet_cost": mc.estimated_financial_exposure[
                "average_unmet_demand_cost"
            ],
        }

        days_text = (
            f"{item.days_of_inventory_remaining} days"
            if item.days_of_inventory_remaining is not None
            else "N/A (0 demand)"
        )

        # 1. Reorder now
        if item.risk_level == "High" or mc.stockout_probability >= 0.40:
            recommendations.append(
                Recommendation(
                    action_type="Reorder Now",
                    title=f"Reorder now: {p.name} ({p.sku})",
                    category="Stockout Prevention",
                    priority="High",
                    product_id=p.id,
                    product_name=p.name,
                    sku=p.sku,
                    rationale=(
                        f"Stock is {p.current_stock} units (cover: {days_text}, reorder level: "
                        f"{p.reorder_level}) with {mc.stockout_probability * 100:.1f}% simulated "
                        f"stockout probability over {duration_days} days and avg unmet demand of "
                        f"{mc.average_unmet_demand:.1f} units."
                    ),
                    suggested_action=(
                        f"Initiate manual purchase review with {p.supplier.name} "
                        f"(lead time {p.supplier_lead_time_days}d) for at least "
                        f"{mc.replenishment_qty} units."
                    ),
                    supporting_metrics=metrics,
                )
            )

        # 2. Increase safety stock
        elif (
            mc.stockout_probability >= 0.15
            or (item.lead_time_demand > p.reorder_level and item.effective_daily_demand > 0)
        ):
            recommended_rop = max(
                p.reorder_level,
                int(round(item.lead_time_demand + 1.28 * mc.demand_info.base_daily_std * (p.supplier_lead_time_days ** 0.5))),
            )
            recommendations.append(
                Recommendation(
                    action_type="Increase Safety Stock",
                    title=f"Increase safety stock for {p.name} ({p.sku})",
                    category="Buffer Calibration",
                    priority="Medium",
                    product_id=p.id,
                    product_name=p.name,
                    sku=p.sku,
                    rationale=(
                        f"Lead-time demand ({item.lead_time_demand:.1f} units) or simulated "
                        f"stockout probability ({mc.stockout_probability * 100:.1f}%) indicates "
                        f"current reorder level ({p.reorder_level}) leaves thin buffer."
                    ),
                    suggested_action=(
                        f"Review raising reorder level from {p.reorder_level} toward "
                        f"{recommended_rop} units to absorb lead-time and demand variance."
                    ),
                    supporting_metrics=metrics,
                )
            )

        # 3. Investigate demand fluctuations
        if (
            item.forecast_daily_avg is not None
            and avg_demand > 0
            and abs(item.forecast_daily_avg - avg_demand) / avg_demand >= 0.20
        ) or demand_cv >= 0.30:
            recommendations.append(
                Recommendation(
                    action_type="Investigate Demand Fluctuations",
                    title=f"Investigate demand fluctuations on {p.name} ({p.sku})",
                    category="Demand Volatility",
                    priority="Medium",
                    product_id=p.id,
                    product_name=p.name,
                    sku=p.sku,
                    rationale=(
                        f"Forecasted daily demand ({item.forecast_daily_avg}/day) diverges from "
                        f"baseline ({avg_demand}/day) or historical demand CV is high ({demand_cv:.2f})."
                    ),
                    suggested_action=(
                        "Audit recent orders and seasonal patterns before locking replenishment quantities."
                    ),
                    supporting_metrics=metrics,
                )
            )

        # 4. Review supplier reliability
        if rel_score is not None and rel_score < 85.0 and (
            item.risk_level in ("High", "Medium") or mc.stockout_probability >= 0.05
        ):
            recommendations.append(
                Recommendation(
                    action_type="Review Supplier Reliability",
                    title=f"Review supplier reliability for {p.name} ({p.sku})",
                    category="Supplier Risk",
                    priority="Medium" if item.risk_level != "High" else "High",
                    product_id=p.id,
                    product_name=p.name,
                    sku=p.sku,
                    rationale=(
                        f"Supplier {p.supplier.name} has a reliability score of {rel_score:.1f}% "
                        f"with a {p.supplier_lead_time_days}-day lead time while product carries "
                        f"{item.risk_level} risk ({mc.stockout_probability * 100:.1f}% stockout probability)."
                    ),
                    suggested_action=(
                        "Evaluate backup suppliers or adjust planning lead time to reflect delivery delays."
                    ),
                    supporting_metrics=metrics,
                )
            )

        # 5. Reduce excess inventory
        if item.is_excess_stock and mc.stockout_probability < 0.05:
            recommendations.append(
                Recommendation(
                    action_type="Reduce Excess Inventory",
                    title=f"Reduce excess inventory for {p.name} ({p.sku})",
                    category="Capital Optimization",
                    priority="Low",
                    product_id=p.id,
                    product_name=p.name,
                    sku=p.sku,
                    rationale=(
                        f"Current stock ({p.current_stock} units, ~{days_text} cover) exceeds 90 days "
                        f"of demand with {mc.stockout_probability * 100:.1f}% simulated stockout risk."
                    ),
                    suggested_action=(
                        "Pause replenishment reviews and evaluate reallocating or drawing down surplus stock."
                    ),
                    supporting_metrics=metrics,
                )
            )

        # 6. Monitor stock (catch-all for medium watch items without an action yet)
        if not any(r.product_id == p.id for r in recommendations) and (
            item.risk_level == "Medium" or mc.stockout_probability >= 0.05
        ):
            recommendations.append(
                Recommendation(
                    action_type="Monitor Stock",
                    title=f"Monitor stock levels for {p.name} ({p.sku})",
                    category="Routine Watch",
                    priority="Low",
                    product_id=p.id,
                    product_name=p.name,
                    sku=p.sku,
                    rationale=(
                        f"Product is {item.risk_level} risk with {p.current_stock} units on hand "
                        f"({days_text} cover) and {mc.stockout_probability * 100:.1f}% simulated stockout probability."
                    ),
                    suggested_action=(
                        "Maintain weekly consumption tracking and verify upcoming supplier schedules."
                    ),
                    supporting_metrics=metrics,
                )
            )

    priority_rank = {"High": 0, "Medium": 1, "Low": 2}
    recommendations.sort(
        key=lambda r: (
            priority_rank.get(r.priority, 3),
            -r.supporting_metrics.get("mc_stockout_probability", 0.0),
        )
    )
    return recommendations[:limit]


def build_risk_overview_chart(counts: Dict[str, int]) -> str:
    """Create a compact Plotly bar chart for risk distribution."""
    labels = ["High<br>Risk", "Medium<br>Risk", "Low<br>Risk"]
    values = [counts.get("High", 0), counts.get("Medium", 0), counts.get("Low", 0)]
    colors = ["#dc2626", "#d97706", "#059669"]

    fig = go.Figure(
        data=[
            go.Bar(
                x=labels,
                y=values,
                marker_color=colors,
                text=values,
                textposition="outside",
                hovertemplate="<b>%{x}</b><br>%{y} SKU(s)<extra></extra>",
            )
        ]
    )
    fig.update_layout(
        yaxis_title="Products",
        template="plotly_white",
        font={"family": "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif", "size": 11, "color": "#475569"},
        margin={"l": 38, "r": 12, "t": 18, "b": 34},
        height=245,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )
    fig.update_yaxes(dtick=1, rangemode="tozero", gridcolor="#f1f5f9")
    return plotly_plot(
        fig,
        output_type="div",
        include_plotlyjs=False,
        config={"displayModeBar": False, "responsive": True},
    )
