"""
Fair Monte Carlo comparison between Traditional and SupplySage inventory strategies.

Both strategies are evaluated on identical initial stock, identical sampled demand
trajectories, and identical sampled supplier delivery delays (common random numbers).
"""
import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import numpy as np

from forecasting.services import generate_demand_forecast
from inventory.models import Product
from simulation.monte_carlo import (
    MONTE_CARLO_DISCLAIMER,
    MonteCarloInput,
    derive_delay_uncertainty,
    derive_demand_distribution,
    execute_vectorized_inventory_simulation,
    generate_stochastic_matrices,
    get_pending_incoming_schedule,
)
from simulation.services import compute_replenishment_qty

EXCESS_COVER_BENCHMARK_DAYS = 60
ESTIMATED_ANNUAL_HOLDING_RATE = 0.20  # Documented assumption (20% annual carrying cost)


def _safe_pct_change(new_val: float, baseline_val: float) -> Optional[float]:
    """Compute percentage change relative to baseline; returns None if baseline is 0."""
    if abs(baseline_val) < 1e-9:
        return None
    return round(((new_val - baseline_val) / abs(baseline_val)) * 100.0, 2)


@dataclass
class StrategyPolicyParams:
    """Decision parameters governing an inventory replenishment policy."""

    strategy_name: str
    demand_signal_source: str
    estimated_daily_demand: float
    reorder_point: float
    replenishment_batch_size: float
    safety_stock_buffer: float
    rationale: str


@dataclass
class StrategyOutcomeMetrics:
    """Simulation performance metrics for a single inventory strategy."""

    policy: StrategyPolicyParams
    stockout_probability: float
    service_level: float
    average_unmet_demand: float
    average_inventory: float
    remaining_inventory: float
    average_stockout_days: float
    replenishment_requirements: Dict[str, float]
    inventory_utilization: float
    excess_inventory: float
    financial_exposure: Dict[str, float]


@dataclass
class StrategyComparisonResult:
    """Side-by-side comparison under identical simulation realizations."""

    product_id: int
    sku: str
    product_name: str
    inputs: MonteCarloInput
    seed_used: int
    traditional: StrategyOutcomeMetrics
    supplysage: StrategyOutcomeMetrics
    comparison_deltas: Dict[str, Any]
    explanation: Dict[str, Any]
    shared_conditions: List[str] = field(default_factory=list)
    disclaimer: str = MONTE_CARLO_DISCLAIMER


def _build_traditional_policy(product: Product) -> StrategyPolicyParams:
    """Traditional reactive policy: moving-average demand + static reorder point."""
    ma_forecast = generate_demand_forecast(product, horizon_days=7, prefer_ml=False)
    if ma_forecast.has_sufficient_data:
        ma_demand = ma_forecast.moving_average_7d
        source = f"7-day moving average ({ma_demand:.2f}/day)"
    else:
        ma_demand = float(product.average_daily_demand)
        source = f"configured average_daily_demand ({ma_demand:.2f}/day)"

    batch_size = (
        float(
            compute_replenishment_qty(
                reorder_level=product.reorder_level,
                base_daily_demand=ma_demand,
                lead_time_days=product.supplier_lead_time_days,
            )
        )
        if ma_demand > 0
        else 0.0
    )

    return StrategyPolicyParams(
        strategy_name="Traditional Strategy",
        demand_signal_source=source,
        estimated_daily_demand=round(ma_demand, 2),
        reorder_point=float(product.reorder_level),
        replenishment_batch_size=batch_size,
        safety_stock_buffer=0.0,
        rationale=(
            "Uses moving-average demand with the static configured reorder level "
            "and standard lead-time batch sizing without supplier-reliability or variance buffers."
        ),
    )


def _build_supplysage_policy(
    product: Product,
    base_std: float,
) -> StrategyPolicyParams:
    """
    SupplySage policy: forecast-informed demand + demand variability safety stock
    + supplier reliability lead-time awareness.
    """
    forecast = generate_demand_forecast(product, horizon_days=7, prefer_ml=True)
    configured = float(product.average_daily_demand)
    if forecast.has_sufficient_data:
        demand_est = max(forecast.forecast_daily_avg, configured * 0.5)
        source = f"{forecast.model_label} ({demand_est:.2f}/day)"
    else:
        demand_est = configured
        source = f"configured average_daily_demand fallback ({demand_est:.2f}/day)"

    if demand_est <= 0.0:
        return StrategyPolicyParams(
            strategy_name="SupplySage Strategy",
            demand_signal_source=source,
            estimated_daily_demand=0.0,
            reorder_point=0.0,
            replenishment_batch_size=0.0,
            safety_stock_buffer=0.0,
            rationale="Zero demand estimated; no dynamic reorder buffer required.",
        )

    base_lead = float(product.supplier_lead_time_days)
    supplier = getattr(product, "supplier", None)
    rel_score = (
        float(supplier.reliability_score)
        if supplier and supplier.reliability_score is not None
        else 85.0
    )

    p_late = max(0.0, min(1.0, (100.0 - rel_score) / 100.0))
    expected_extra_delay = max(1.0, base_lead * 0.25) * p_late
    planning_lead = base_lead + expected_extra_delay + (1.0 if rel_score < 80.0 else 0.0)

    z_factor = 1.65 if rel_score < 85.0 else 1.28
    safety_stock = round(z_factor * base_std * math.sqrt(max(1.0, planning_lead)), 2)

    dynamic_rop = round(
        max(float(product.reorder_level), demand_est * planning_lead + safety_stock),
        2,
    )
    batch_size = float(
        max(
            int(round(demand_est * planning_lead * 1.5)),
            int(round(dynamic_rop * 1.25)),
            10,
        )
    )

    return StrategyPolicyParams(
        strategy_name="SupplySage Strategy",
        demand_signal_source=source,
        estimated_daily_demand=round(demand_est, 2),
        reorder_point=dynamic_rop,
        replenishment_batch_size=batch_size,
        safety_stock_buffer=safety_stock,
        rationale=(
            f"Combines {source}, demand-variability safety stock ({safety_stock:.1f} units, z={z_factor}), "
            f"and supplier reliability ({rel_score:.1f}%) lead-time adjustment ({planning_lead:.1f}d)."
        ),
    )


def _summarize_strategy_trace(
    *,
    policy: StrategyPolicyParams,
    trace,
    initial_stock: int,
    base_daily_mean: float,
    unit_price: float,
    iterations: int,
    duration_days: int,
) -> StrategyOutcomeMetrics:
    stockout_prob = round(float(np.sum(trace.stockout_occurred)) / iterations, 4)
    avg_unmet = round(float(np.mean(trace.unmet_demand)), 2)
    avg_remaining = round(float(np.mean(trace.ending_stock)), 2)
    avg_inventory = round(float(np.mean(trace.average_stock)), 2)
    avg_stockout_days = round(float(np.mean(trace.stockout_days)), 2)
    avg_orders = round(float(np.mean(trace.orders_triggered)), 2)
    avg_units_ordered = round(float(np.mean(trace.units_ordered)), 2)

    avg_consumed = float(np.mean(trace.consumed_inventory))
    avg_total_demand = float(np.mean(trace.total_demand))
    service_level = (
        round(min(1.0, avg_consumed / avg_total_demand), 4)
        if avg_total_demand > 0.0
        else 1.0
    )

    available_supply = float(initial_stock) + trace.units_received
    util_per_iter = np.where(
        available_supply > 0.0,
        trace.consumed_inventory / np.maximum(available_supply, 1e-9),
        0.0,
    )
    avg_utilization = round(float(np.mean(util_per_iter)), 4)

    excess_threshold = EXCESS_COVER_BENCHMARK_DAYS * max(0.0, base_daily_mean)
    excess_per_iter = np.maximum(0.0, trace.ending_stock - excess_threshold)
    avg_excess = round(float(np.mean(excess_per_iter)), 2)

    unmet_cost = round(avg_unmet * unit_price, 2)
    ending_val = round(avg_remaining * unit_price, 2)
    excess_val = round(avg_excess * unit_price, 2)
    estimated_holding_cost = round(
        avg_inventory * unit_price * ESTIMATED_ANNUAL_HOLDING_RATE * (duration_days / 365.0),
        2,
    )

    return StrategyOutcomeMetrics(
        policy=policy,
        stockout_probability=stockout_prob,
        service_level=service_level,
        average_unmet_demand=avg_unmet,
        average_inventory=avg_inventory,
        remaining_inventory=avg_remaining,
        average_stockout_days=avg_stockout_days,
        replenishment_requirements={
            "average_orders_triggered": avg_orders,
            "average_units_ordered": avg_units_ordered,
            "reorder_point": policy.reorder_point,
            "batch_size": policy.replenishment_batch_size,
        },
        inventory_utilization=avg_utilization,
        excess_inventory=avg_excess,
        financial_exposure={
            "unmet_demand_acquisition_cost": unmet_cost,
            "ending_inventory_value": ending_val,
            "excess_inventory_value": excess_val,
            "estimated_holding_cost": estimated_holding_cost,
            "total_exposure_cost": round(unmet_cost + excess_val, 2),
        },
    )


def compare_inventory_strategies(
    product: Product,
    sim_input: MonteCarloInput,
) -> StrategyComparisonResult:
    """
    Compare Traditional vs SupplySage replenishment strategies under identical
    Monte Carlo demand and supplier delay realizations (common random numbers).
    """
    seed_used = (
        sim_input.random_seed
        if sim_input.random_seed is not None
        else int(np.random.SeedSequence().entropy % (2**31 - 1))
    )
    rng = np.random.default_rng(seed_used)

    demand_info = derive_demand_distribution(product, sim_input.demand_increase_pct)
    delay_info = derive_delay_uncertainty(product, sim_input.supplier_delay_days)

    demand_matrix, lead_time_matrix = generate_stochastic_matrices(
        iterations=sim_input.iterations,
        duration_days=sim_input.duration_days,
        demand_info=demand_info,
        delay_info=delay_info,
        rng=rng,
    )

    trad_policy = _build_traditional_policy(product)
    sage_policy = _build_supplysage_policy(product, base_std=demand_info.base_daily_std)
    scheduled_incoming = get_pending_incoming_schedule(product, sim_input.duration_days)

    trad_trace = execute_vectorized_inventory_simulation(
        initial_stock=product.available_stock,
        reorder_threshold=trad_policy.reorder_point,
        replenishment_qty=trad_policy.replenishment_batch_size,
        demand_matrix=demand_matrix,
        lead_time_matrix=lead_time_matrix,
        scheduled_incoming=scheduled_incoming,
    )

    sage_trace = execute_vectorized_inventory_simulation(
        initial_stock=product.available_stock,
        reorder_threshold=sage_policy.reorder_point,
        replenishment_qty=sage_policy.replenishment_batch_size,
        demand_matrix=demand_matrix,
        lead_time_matrix=lead_time_matrix,
        scheduled_incoming=scheduled_incoming,
    )

    unit_price = float(product.unit_price)
    trad_metrics = _summarize_strategy_trace(
        policy=trad_policy,
        trace=trad_trace,
        initial_stock=product.available_stock,
        base_daily_mean=demand_info.base_daily_mean,
        unit_price=unit_price,
        iterations=sim_input.iterations,
        duration_days=sim_input.duration_days,
    )
    sage_metrics = _summarize_strategy_trace(
        policy=sage_policy,
        trace=sage_trace,
        initial_stock=product.available_stock,
        base_daily_mean=demand_info.base_daily_mean,
        unit_price=unit_price,
        iterations=sim_input.iterations,
        duration_days=sim_input.duration_days,
    )

    stockout_delta = round(
        sage_metrics.stockout_probability - trad_metrics.stockout_probability, 4
    )
    service_level_delta = round(
        sage_metrics.service_level - trad_metrics.service_level, 4
    )
    unmet_delta = round(
        sage_metrics.average_unmet_demand - trad_metrics.average_unmet_demand, 2
    )
    avg_inv_delta = round(
        sage_metrics.average_inventory - trad_metrics.average_inventory, 2
    )
    remaining_delta = round(
        sage_metrics.remaining_inventory - trad_metrics.remaining_inventory, 2
    )
    excess_delta = round(
        sage_metrics.excess_inventory - trad_metrics.excess_inventory, 2
    )
    holding_delta = round(
        sage_metrics.financial_exposure["estimated_holding_cost"]
        - trad_metrics.financial_exposure["estimated_holding_cost"],
        2,
    )
    exposure_delta = round(
        sage_metrics.financial_exposure["total_exposure_cost"]
        - trad_metrics.financial_exposure["total_exposure_cost"],
        2,
    )

    if stockout_delta < 0 and unmet_delta <= 0:
        outcome_note = (
            f"Under this simulation, SupplySage reduced stockout probability by "
            f"{abs(stockout_delta) * 100:.2f} percentage points and reduced average unmet "
            f"demand by {abs(unmet_delta):.2f} units."
        )
        better_strategy = "SupplySage"
    elif stockout_delta > 0 or unmet_delta > 0:
        outcome_note = (
            "Under this simulation, Traditional had lower stockout risk or unmet demand."
        )
        better_strategy = "Traditional"
    elif exposure_delta < 0:
        outcome_note = (
            f"Both strategies had equal stockout risk; SupplySage reduced estimated exposure by "
            f"${abs(exposure_delta):,.2f}."
        )
        better_strategy = "SupplySage"
    elif exposure_delta > 0:
        outcome_note = (
            f"Both strategies had equal stockout risk; Traditional had lower estimated exposure by "
            f"${abs(exposure_delta):,.2f}."
        )
        better_strategy = "Traditional"
    else:
        outcome_note = (
            "Both strategies produced identical outcomes under the simulated conditions."
        )
        better_strategy = "Tie"

    trade_offs: List[str] = []
    if avg_inv_delta > 0:
        trade_offs.append(
            f"SupplySage carries {avg_inv_delta:.1f} more units on average "
            f"(estimated holding cost difference: ${holding_delta:+,.2f} over {sim_input.duration_days}d at 20%/yr)."
        )
    elif avg_inv_delta < 0:
        trade_offs.append(
            f"SupplySage carries {abs(avg_inv_delta):.1f} fewer units on average."
        )
    if unmet_delta < 0:
        trade_offs.append(
            f"SupplySage avoids {abs(unmet_delta):.1f} units of unmet demand on average."
        )
    elif unmet_delta > 0:
        trade_offs.append(
            f"Traditional avoids {unmet_delta:.1f} units of unmet demand on average."
        )
    if not trade_offs:
        trade_offs.append("No material inventory or service-level trade-off observed in this run.")

    confidence_note = (
        f"Computed across {sim_input.iterations} paired common-random-number iterations (seed={seed_used}). "
        + (
            "Relies on fallback demand or reliability assumptions; collect more historical observations to improve confidence."
            if (demand_info.is_fallback or delay_info.is_fallback)
            else "Demand variability is empirically derived from historical records."
        )
    )

    return StrategyComparisonResult(
        product_id=product.id,
        sku=product.sku,
        product_name=product.name,
        inputs=sim_input,
        seed_used=seed_used,
        traditional=trad_metrics,
        supplysage=sage_metrics,
        comparison_deltas={
            "stockout_probability_delta": stockout_delta,
            "stockout_probability_pct_change": _safe_pct_change(
                sage_metrics.stockout_probability, trad_metrics.stockout_probability
            ),
            "service_level_delta": service_level_delta,
            "average_unmet_demand_delta": unmet_delta,
            "unmet_demand_pct_change": _safe_pct_change(
                sage_metrics.average_unmet_demand, trad_metrics.average_unmet_demand
            ),
            "average_inventory_delta": avg_inv_delta,
            "average_inventory_pct_change": _safe_pct_change(
                sage_metrics.average_inventory, trad_metrics.average_inventory
            ),
            "remaining_inventory_delta": remaining_delta,
            "excess_inventory_delta": excess_delta,
            "estimated_holding_cost_delta": holding_delta,
            "total_exposure_cost_delta": exposure_delta,
            "total_exposure_pct_change": _safe_pct_change(
                sage_metrics.financial_exposure["total_exposure_cost"],
                trad_metrics.financial_exposure["total_exposure_cost"],
            ),
            "summary": outcome_note,
        },
        explanation={
            "why_they_differ": (
                f"Traditional orders at a static {trad_policy.reorder_point:.0f}-unit reorder point using "
                f"{trad_policy.demand_signal_source}. SupplySage sets a dynamic {sage_policy.reorder_point:.0f}-unit "
                f"reorder point incorporating {sage_policy.demand_signal_source}, demand variance safety stock "
                f"({sage_policy.safety_stock_buffer:.1f} units), and supplier delivery reliability."
            ),
            "better_strategy_for_scenario": better_strategy,
            "trade_offs": trade_offs,
            "confidence_note": confidence_note,
        },
        shared_conditions=[
            f"Identical initial stock: {product.current_stock} units.",
            f"Identical {sim_input.iterations} x {sim_input.duration_days}-day sampled demand matrix (seed={seed_used}).",
            f"Identical supplier lead-time realizations (+{sim_input.supplier_delay_days}d shock; {delay_info.late_delivery_probability * 100:.1f}% late risk).",
            f"Excess inventory benchmark: ending stock exceeding {EXCESS_COVER_BENCHMARK_DAYS} days of base demand ({EXCESS_COVER_BENCHMARK_DAYS * demand_info.base_daily_mean:.1f} units).",
            "Holding-cost estimate uses a documented 20% annual carrying-cost assumption on average inventory.",
            "Inventory utilization = fulfilled demand / (initial stock + replenished units received).",
        ],
    )
