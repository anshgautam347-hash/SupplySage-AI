"""
Deterministic what-if disruption simulator.

Designed with a pure trace-execution helper (`run_single_trace`) so a future
Monte Carlo simulation engine can sample demand and lead-time distributions across
many iterations using the same inventory state-transition rules.
"""
from dataclasses import dataclass, field
from typing import List, Optional

import plotly.graph_objects as go
from plotly.offline import plot as plotly_plot

from inventory.models import Product

SIMULATION_DISCLAIMER = (
    "Simulation outputs are deterministic estimates calculated strictly from the supplied "
    "scenario inputs and stated replenishment assumptions — not guaranteed forecasts."
)


@dataclass(frozen=True)
class SimulationInput:
    """Parameters governing a deterministic disruption scenario."""

    demand_increase_pct: float = 0.0
    supplier_delay_days: int = 0
    duration_days: int = 30


@dataclass
class ScenarioOutcome:
    """Projected trajectory and summary metrics for a single simulation trace."""

    label: str
    daily_demand: float
    effective_lead_time_days: int
    projected_demand: float
    remaining_stock: float
    unmet_demand: float
    stockout_occurred: bool
    stockout_day: Optional[int]
    stockout_status: str
    replenishments_received: int
    daily_stock_series: List[float] = field(default_factory=list)
    daily_unmet_series: List[float] = field(default_factory=list)


@dataclass
class SimulationComparison:
    """Side-by-side comparison of Baseline vs Disrupted Scenario."""

    product: Product
    inputs: SimulationInput
    baseline: ScenarioOutcome
    scenario: ScenarioOutcome
    replenishment_qty: int
    delta_remaining_stock: float
    delta_unmet_demand: float
    delta_projected_demand: float
    assumptions: List[str]
    disclaimer: str = SIMULATION_DISCLAIMER


def compute_replenishment_qty(
    reorder_level: int,
    base_daily_demand: float,
    lead_time_days: int,
) -> int:
    """Compute a transparent simulated replenishment batch size."""
    lead_time_cover = int(round(base_daily_demand * lead_time_days * 1.5))
    return max(reorder_level * 2, lead_time_cover, 10)


def run_single_trace(
    *,
    label: str,
    initial_stock: int,
    reorder_level: int,
    daily_demand: float,
    effective_lead_time_days: int,
    duration_days: int,
    replenishment_qty: int,
) -> ScenarioOutcome:
    """
    Execute a deterministic day-by-day inventory simulation trace.

    Pure function suitable for single-run what-if analysis or repeated sampling in a
    future Monte Carlo engine.
    """
    stock = float(max(0, initial_stock))
    on_order = 0.0
    arrival_day: Optional[int] = None
    unmet_total = 0.0
    stockout_day: Optional[int] = None
    replenishments_received = 0

    daily_stock_series: List[float] = []
    daily_unmet_series: List[float] = []

    for day in range(1, duration_days + 1):
        # 1. Receive any replenishment scheduled to arrive today
        if arrival_day is not None and day == arrival_day:
            stock += on_order
            on_order = 0.0
            arrival_day = None
            replenishments_received += 1

        # 2. Fulfill daily demand
        if stock >= daily_demand:
            stock -= daily_demand
        else:
            shortfall = daily_demand - stock
            unmet_total += shortfall
            stock = 0.0
            if stockout_day is None and daily_demand > 0:
                stockout_day = day

        # 3. Trigger simulated replenishment if at/below reorder threshold and none open
        if stock <= reorder_level and on_order == 0.0 and daily_demand > 0:
            on_order = float(replenishment_qty)
            arrival_day = day + max(1, effective_lead_time_days)

        daily_stock_series.append(round(stock, 2))
        daily_unmet_series.append(round(unmet_total, 2))

    projected_demand = round(daily_demand * duration_days, 2)
    stockout_occurred = stockout_day is not None
    stockout_status = (
        f"Estimated Stockout on Day {stockout_day}"
        if stockout_occurred
        else "No Stockout Projected"
    )

    return ScenarioOutcome(
        label=label,
        daily_demand=round(daily_demand, 2),
        effective_lead_time_days=effective_lead_time_days,
        projected_demand=projected_demand,
        remaining_stock=round(stock, 2),
        unmet_demand=round(unmet_total, 2),
        stockout_occurred=stockout_occurred,
        stockout_day=stockout_day,
        stockout_status=stockout_status,
        replenishments_received=replenishments_received,
        daily_stock_series=daily_stock_series,
        daily_unmet_series=daily_unmet_series,
    )


def run_product_simulation(
    product: Product,
    sim_input: SimulationInput,
) -> SimulationComparison:
    """Compare a baseline trajectory against a disrupted scenario for a product."""
    base_demand = float(product.average_daily_demand)
    scenario_demand = max(0.0, base_demand * (1.0 + sim_input.demand_increase_pct / 100.0))

    base_lead_time = int(product.supplier_lead_time_days)
    scenario_lead_time = base_lead_time + max(0, int(sim_input.supplier_delay_days))

    replenishment_qty = compute_replenishment_qty(
        reorder_level=product.reorder_level,
        base_daily_demand=base_demand,
        lead_time_days=base_lead_time,
    )

    baseline = run_single_trace(
        label="Baseline",
        initial_stock=product.current_stock,
        reorder_level=product.reorder_level,
        daily_demand=base_demand,
        effective_lead_time_days=base_lead_time,
        duration_days=sim_input.duration_days,
        replenishment_qty=replenishment_qty,
    )

    scenario = run_single_trace(
        label="Disrupted Scenario",
        initial_stock=product.current_stock,
        reorder_level=product.reorder_level,
        daily_demand=scenario_demand,
        effective_lead_time_days=scenario_lead_time,
        duration_days=sim_input.duration_days,
        replenishment_qty=replenishment_qty,
    )

    assumptions = [
        f"Starting stock: {product.current_stock} units; reorder threshold: {product.reorder_level} units.",
        f"Baseline daily demand: {base_demand:.2f} units/day; Scenario daily demand: {scenario_demand:.2f} units/day ({sim_input.demand_increase_pct:+.1f}%).",
        f"Baseline lead time: {base_lead_time} day(s); Scenario lead time: {scenario_lead_time} day(s) (+{sim_input.supplier_delay_days} day delay).",
        f"Simulated replenishment rule: when stock <= {product.reorder_level} and no order is open, a batch of {replenishment_qty} units arrives after the scenario's effective lead time.",
        "Daily demand is modeled deterministically as constant across the simulation horizon.",
    ]

    return SimulationComparison(
        product=product,
        inputs=sim_input,
        baseline=baseline,
        scenario=scenario,
        replenishment_qty=replenishment_qty,
        delta_remaining_stock=round(scenario.remaining_stock - baseline.remaining_stock, 2),
        delta_unmet_demand=round(scenario.unmet_demand - baseline.unmet_demand, 2),
        delta_projected_demand=round(scenario.projected_demand - baseline.projected_demand, 2),
        assumptions=assumptions,
    )


def build_simulation_plotly_chart(comparison: SimulationComparison) -> str:
    """Render Baseline vs Disrupted Scenario inventory trajectory chart."""
    days = list(range(1, comparison.inputs.duration_days + 1))

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=days,
            y=comparison.baseline.daily_stock_series,
            mode="lines",
            name="Baseline Stock (Est.)",
            line={"color": "#1d4ed8", "width": 2.2},
        )
    )
    fig.add_trace(
        go.Scatter(
            x=days,
            y=comparison.scenario.daily_stock_series,
            mode="lines",
            name="Disrupted Scenario (Est.)",
            line={"color": "#dc2626", "width": 2.2, "dash": "dash"},
        )
    )
    fig.add_hline(
        y=comparison.product.reorder_level,
        line_dash="dot",
        line_color="#d97706",
        annotation_text=f"Reorder Level ({comparison.product.reorder_level})",
        annotation_position="top right",
    )

    fig.update_layout(
        xaxis_title="Simulation Day",
        yaxis_title="Stock on Hand (Units)",
        template="plotly_white",
        font={"family": "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif", "size": 11, "color": "#475569"},
        hovermode="x unified",
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0},
        margin={"l": 44, "r": 16, "t": 34, "b": 38},
        height=300,
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )
    fig.update_yaxes(rangemode="tozero", gridcolor="#f1f5f9")
    fig.update_xaxes(gridcolor="#f8fafc")
    return plotly_plot(
        fig,
        output_type="div",
        include_plotlyjs=False,
        config={"displayModeBar": False, "responsive": True},
    )
