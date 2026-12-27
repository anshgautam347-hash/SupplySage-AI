"""
Stochastic Monte Carlo supply chain simulation engine.

Models demand variability (empirically derived from historical DemandRecord data
when available, with documented fallback assumptions when sparse) and supplier
delivery delay uncertainty derived from supplier reliability scores.
"""
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from forecasting.models import DemandRecord
from inventory.models import Product
from simulation.services import compute_replenishment_qty

MIN_HIST_RECORDS_FOR_EMPIRICAL_STD = 3
DEFAULT_FALLBACK_CV = 0.15
DEFAULT_ITERATIONS = 500
MIN_ITERATIONS = 10
MAX_ITERATIONS = 5000
MIN_ITERATIONS_FOR_P95 = 20

MONTE_CARLO_DISCLAIMER = (
    "Monte Carlo outputs represent simulated outcome distributions conditioned on the "
    "supplied scenario inputs, historical demand sample, and stated delay assumptions. "
    "They are decision-support estimates and not guaranteed real-world outcomes."
)


@dataclass(frozen=True)
class MonteCarloInput:
    """Validated parameters for stochastic Monte Carlo simulation."""

    demand_increase_pct: float = 0.0
    supplier_delay_days: int = 0
    duration_days: int = 30
    iterations: int = DEFAULT_ITERATIONS
    random_seed: Optional[int] = 42


@dataclass
class DemandDistributionInfo:
    """Summary of how daily demand variability was parameterized."""

    source: str  # "historical_demand_records", "fallback_assumed_15pct_cv", or "zero_demand"
    historical_record_count: int
    base_daily_mean: float
    base_daily_std: float
    scenario_daily_mean: float
    scenario_daily_std: float
    is_fallback: bool
    note: str


@dataclass
class DelayUncertaintyInfo:
    """Summary of supplier delivery delay assumptions."""

    base_lead_time_days: int
    scenario_delay_days: int
    supplier_reliability_score: Optional[float]
    late_delivery_probability: float
    expected_extra_delay_when_late: float
    is_fallback: bool
    note: str


@dataclass
class VectorizedSimulationTrace:
    """Raw per-iteration arrays returned by the vectorized NumPy engine."""

    ending_stock: np.ndarray
    average_stock: np.ndarray
    min_stock: np.ndarray
    unmet_demand: np.ndarray
    consumed_inventory: np.ndarray
    total_demand: np.ndarray
    stockout_occurred: np.ndarray
    stockout_days: np.ndarray
    orders_triggered: np.ndarray
    units_ordered: np.ndarray
    units_received: np.ndarray


@dataclass
class MonteCarloResult:
    """Complete stochastic simulation results and statistical summaries."""

    product_id: int
    sku: str
    product_name: str
    inputs: MonteCarloInput
    seed_used: int
    demand_info: DemandDistributionInfo
    delay_info: DelayUncertaintyInfo
    replenishment_qty: int
    stockout_probability: float
    stockout_frequency_count: int
    stockout_frequency_rate: float
    service_level: float
    average_stockout_days: float
    conditional_shortage_duration_days: float
    max_stockout_days: int
    average_unmet_demand: float
    average_remaining_inventory: float
    average_inventory_level: float
    minimum_inventory: float
    expected_inventory_consumption: float
    expected_total_demand: float
    best_case_outcome: Dict[str, Any]
    worst_case_outcome: Dict[str, Any]
    median_outcome: Dict[str, Any]
    p90_outcome: Dict[str, Any]
    p95_outcome: Optional[Dict[str, Any]]
    percentiles: Dict[str, Dict[str, float]]
    estimated_financial_exposure: Dict[str, Any]
    uses_fallback_assumptions: bool
    assumptions: List[str] = field(default_factory=list)
    disclaimer: str = MONTE_CARLO_DISCLAIMER


def validate_monte_carlo_params(
    *,
    demand_increase_pct: float = 0.0,
    supplier_delay_days: int = 0,
    duration_days: int = 30,
    iterations: int = DEFAULT_ITERATIONS,
    random_seed: Optional[int] = 42,
) -> MonteCarloInput:
    """Validate Monte Carlo input bounds strictly."""
    try:
        demand_pct = float(demand_increase_pct)
        delay_days = int(supplier_delay_days)
        horizon = int(duration_days)
        iters = int(iterations)
        seed = int(random_seed) if random_seed is not None else None
    except (TypeError, ValueError) as exc:
        raise ValueError("Simulation parameters must be valid numbers.") from exc

    if not np.isfinite(demand_pct) or not (-80.0 <= demand_pct <= 500.0):
        raise ValueError("demand_increase_pct must be between -80 and 500.")
    if not (0 <= delay_days <= 180):
        raise ValueError("supplier_delay_days must be between 0 and 180.")
    if not (1 <= horizon <= 180):
        raise ValueError("duration_days must be between 1 and 180.")
    if not (MIN_ITERATIONS <= iters <= MAX_ITERATIONS):
        raise ValueError(
            f"iterations must be between {MIN_ITERATIONS} and {MAX_ITERATIONS}."
        )
    if seed is not None and seed < 0:
        raise ValueError("random_seed must be a non-negative integer when provided.")

    return MonteCarloInput(
        demand_increase_pct=demand_pct,
        supplier_delay_days=delay_days,
        duration_days=horizon,
        iterations=iters,
        random_seed=seed,
    )


def derive_demand_distribution(
    product: Product,
    demand_increase_pct: float,
) -> DemandDistributionInfo:
    """
    Parameterize daily demand distribution from historical DemandRecord rows if >= 3 exist;
    otherwise document fallback variability around product.average_daily_demand.
    """
    hist_values = list(
        DemandRecord.objects.filter(product=product)
        .order_by("date")
        .values_list("units_demanded", flat=True)
    )
    n_hist = len(hist_values)
    scale = max(0.0, 1.0 + demand_increase_pct / 100.0)
    configured_avg = max(0.0, float(product.average_daily_demand))

    if n_hist >= MIN_HIST_RECORDS_FOR_EMPIRICAL_STD:
        arr = np.array(hist_values, dtype=float)
        arr = np.maximum(0.0, arr[np.isfinite(arr)])
        emp_mean = float(np.mean(arr)) if len(arr) else 0.0
        emp_std = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0

        if emp_mean == 0.0 and configured_avg == 0.0:
            return DemandDistributionInfo(
                source="zero_demand",
                historical_record_count=n_hist,
                base_daily_mean=0.0,
                base_daily_std=0.0,
                scenario_daily_mean=0.0,
                scenario_daily_std=0.0,
                is_fallback=False,
                note="Historical records and average daily demand are both zero.",
            )

        use_fallback = emp_mean <= 0.0
        base_mean = emp_mean if emp_mean > 0 else configured_avg
        base_std = emp_std if emp_mean > 0 else round(configured_avg * DEFAULT_FALLBACK_CV, 4)
        note = (
            f"Daily demand mean ({base_mean:.2f}) and sample std ({base_std:.2f}) "
            f"derived from {n_hist} historical DemandRecord observations."
            if not use_fallback
            else (
                f"Historical demand mean is 0 across {n_hist} records; falling back to "
                f"configured average_daily_demand ({configured_avg:.2f}/day) with 15% CV."
            )
        )
        return DemandDistributionInfo(
            source="historical_demand_records" if not use_fallback else "fallback_assumed_15pct_cv",
            historical_record_count=n_hist,
            base_daily_mean=round(base_mean, 4),
            base_daily_std=round(base_std, 4),
            scenario_daily_mean=round(base_mean * scale, 4),
            scenario_daily_std=round(base_std * scale, 4),
            is_fallback=use_fallback,
            note=note,
        )

    if configured_avg <= 0.0:
        return DemandDistributionInfo(
            source="zero_demand",
            historical_record_count=n_hist,
            base_daily_mean=0.0,
            base_daily_std=0.0,
            scenario_daily_mean=0.0,
            scenario_daily_std=0.0,
            is_fallback=False,
            note=(
                f"Only {n_hist} historical record(s) found and average_daily_demand is 0; "
                "zero demand modeled."
            ),
        )

    fallback_std = configured_avg * DEFAULT_FALLBACK_CV
    return DemandDistributionInfo(
        source="fallback_assumed_15pct_cv",
        historical_record_count=n_hist,
        base_daily_mean=round(configured_avg, 4),
        base_daily_std=round(fallback_std, 4),
        scenario_daily_mean=round(configured_avg * scale, 4),
        scenario_daily_std=round(fallback_std * scale, 4),
        is_fallback=True,
        note=(
            f"Only {n_hist} historical demand record(s) available (< {MIN_HIST_RECORDS_FOR_EMPIRICAL_STD}); "
            f"using product.average_daily_demand ({configured_avg:.2f}/day) with documented fallback "
            f"coefficient of variation (15%, std={fallback_std:.2f})."
        ),
    )


def derive_delay_uncertainty(
    product: Product,
    supplier_delay_days: int,
) -> DelayUncertaintyInfo:
    """
    Derive supplier lead-time uncertainty from actual SupplierDeliveryRecord history
    when >= 3 dated records exist; otherwise fall back to Supplier.reliability_score.
    """
    base_lead = max(1, int(product.supplier_lead_time_days))
    delay_shock = max(0, int(supplier_delay_days))
    supplier = getattr(product, "supplier", None)

    if supplier is not None:
        from suppliers.models import SupplierDeliveryRecord

        dated = [
            (r.actual_delivery_date - r.promised_delivery_date).days
            for r in SupplierDeliveryRecord.objects.filter(
                supplier=supplier, actual_delivery_date__isnull=False
            )
        ]
        if len(dated) >= 3:
            late_delays = [d for d in dated if d > 0]
            p_late = round(len(late_delays) / len(dated), 4)
            mean_extra = (
                round(sum(late_delays) / len(late_delays), 2)
                if late_delays
                else 1.0
            )
            rel_score = float(supplier.reliability_score) if supplier.reliability_score is not None else None
            return DelayUncertaintyInfo(
                base_lead_time_days=base_lead,
                scenario_delay_days=delay_shock,
                supplier_reliability_score=rel_score,
                late_delivery_probability=p_late,
                expected_extra_delay_when_late=max(1.0, mean_extra),
                is_fallback=False,
                note=(
                    f"Measured from {len(dated)} historical delivery record(s) for '{supplier.name}': "
                    f"{p_late * 100:.1f}% late rate, mean extra delay {mean_extra:.2f}d."
                ),
            )

    if supplier is None or supplier.reliability_score is None:
        return DelayUncertaintyInfo(
            base_lead_time_days=base_lead,
            scenario_delay_days=delay_shock,
            supplier_reliability_score=None,
            late_delivery_probability=0.15,
            expected_extra_delay_when_late=max(1.0, round(base_lead * 0.25, 2)),
            is_fallback=True,
            note=(
                "Supplier delivery history and reliability unavailable; fallback 15% late-delivery "
                "probability applied to replenishment orders."
            ),
        )

    rel_score = float(supplier.reliability_score)
    p_late = round(max(0.0, min(1.0, (100.0 - rel_score) / 100.0)), 4)
    mean_extra = max(1.0, round(base_lead * 0.25, 2))
    return DelayUncertaintyInfo(
        base_lead_time_days=base_lead,
        scenario_delay_days=delay_shock,
        supplier_reliability_score=rel_score,
        late_delivery_probability=p_late,
        expected_extra_delay_when_late=mean_extra,
        is_fallback=True,
        note=(
            f"Insufficient delivery history (<3 records); using configured supplier '{supplier.name}' "
            f"reliability score ({rel_score:.2f}% -> {p_late * 100:.2f}% late chance, mean {mean_extra:.2f}d) "
            f"on top of {base_lead + delay_shock}d expected lead time."
        ),
    )


def get_pending_incoming_schedule(product: Product, duration_days: int) -> Dict[int, float]:
    """
    Read-only lookup of open approved/sent/partial purchase orders for this product,
    returning {arrival_day_1_indexed: quantity}.
    """
    from django.utils import timezone
    from procurement.models import PurchaseOrder

    schedule: Dict[int, float] = {}
    today = timezone.localdate()
    open_pos = PurchaseOrder.objects.filter(
        product=product,
        status__in=[
            PurchaseOrder.STATUS_APPROVED,
            PurchaseOrder.STATUS_SENT,
            PurchaseOrder.STATUS_PARTIALLY_RECEIVED,
        ],
    )
    total_scheduled = 0
    for po in open_pos:
        out = po.outstanding_quantity
        if out <= 0:
            continue
        if po.expected_delivery_date:
            day_idx = max(1, (po.expected_delivery_date - today).days)
        else:
            day_idx = max(1, int(product.supplier_lead_time_days))
        if day_idx <= duration_days:
            schedule[day_idx] = schedule.get(day_idx, 0.0) + float(out)
        total_scheduled += out

    if total_scheduled == 0 and product.in_transit_stock > 0:
        fallback_day = min(duration_days, max(1, int(product.supplier_lead_time_days)))
        schedule[fallback_day] = float(product.in_transit_stock)

    return schedule


def generate_stochastic_matrices(
    *,
    iterations: int,
    duration_days: int,
    demand_info: DemandDistributionInfo,
    delay_info: DelayUncertaintyInfo,
    rng: np.random.Generator,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Generate shared (iterations, duration_days) demand and per-day order-delay matrices.
    Sharing these matrices enables exact apples-to-apples inventory strategy comparisons.
    """
    if demand_info.scenario_daily_mean <= 0.0:
        demand_matrix = np.zeros((iterations, duration_days), dtype=float)
    elif demand_info.scenario_daily_std <= 0.0:
        demand_matrix = np.full(
            (iterations, duration_days),
            demand_info.scenario_daily_mean,
            dtype=float,
        )
    else:
        raw = rng.normal(
            loc=demand_info.scenario_daily_mean,
            scale=demand_info.scenario_daily_std,
            size=(iterations, duration_days),
        )
        demand_matrix = np.maximum(0.0, raw)

    base_effective_lead = max(1, delay_info.base_lead_time_days + delay_info.scenario_delay_days)
    if delay_info.late_delivery_probability <= 0.0:
        lead_time_matrix = np.full((iterations, duration_days), base_effective_lead, dtype=int)
    else:
        is_late = rng.random((iterations, duration_days)) < delay_info.late_delivery_probability
        extra = 1 + rng.poisson(
            lam=max(0.1, delay_info.expected_extra_delay_when_late - 1.0),
            size=(iterations, duration_days),
        )
        lead_time_matrix = np.maximum(1, base_effective_lead + np.where(is_late, extra, 0))

    return demand_matrix, lead_time_matrix


def execute_vectorized_inventory_simulation(
    *,
    initial_stock: int,
    reorder_threshold: float,
    replenishment_qty: float,
    demand_matrix: np.ndarray,
    lead_time_matrix: np.ndarray,
    scheduled_incoming: Optional[Dict[int, float]] = None,
) -> VectorizedSimulationTrace:
    """
    Run vectorized day-by-day simulation across all Monte Carlo iterations simultaneously.
    """
    iterations, duration_days = demand_matrix.shape

    start_stock = float(max(0, initial_stock))
    stock = np.full(iterations, start_stock, dtype=float)
    min_stock = np.full(iterations, start_stock, dtype=float)
    cumulative_stock = np.zeros(iterations, dtype=float)

    on_order = np.zeros(iterations, dtype=float)
    arrival_day = np.full(iterations, -1, dtype=int)
    unmet_total = np.zeros(iterations, dtype=float)
    consumed_total = np.zeros(iterations, dtype=float)
    stockout_days = np.zeros(iterations, dtype=int)
    orders_triggered = np.zeros(iterations, dtype=int)
    units_ordered = np.zeros(iterations, dtype=float)
    units_received = np.zeros(iterations, dtype=float)

    for day in range(1, duration_days + 1):
        # 0. Receive any pending incoming purchase orders scheduled for today
        if scheduled_incoming and day in scheduled_incoming:
            qty_in = scheduled_incoming[day]
            stock += qty_in
            units_received += qty_in

        # 1. Receive scheduled deliveries
        arriving_mask = arrival_day == day
        if np.any(arriving_mask):
            stock[arriving_mask] += on_order[arriving_mask]
            units_received[arriving_mask] += on_order[arriving_mask]
            on_order[arriving_mask] = 0.0
            arrival_day[arriving_mask] = -1

        # 2. Fulfill daily demand
        demand_today = demand_matrix[:, day - 1]
        fulfilled = np.minimum(stock, demand_today)
        shortfall = demand_today - fulfilled

        stock -= fulfilled
        consumed_total += fulfilled
        unmet_total += shortfall
        cumulative_stock += stock
        min_stock = np.minimum(min_stock, stock)

        stockout_today = shortfall > 1e-9
        stockout_days += stockout_today.astype(int)

        # 3. Trigger replenishment when stock <= reorder_threshold and no open order exists
        if replenishment_qty > 0:
            trigger_mask = (
                (stock <= reorder_threshold)
                & (on_order == 0.0)
                & (demand_today > 0.0)
            )
            if np.any(trigger_mask):
                on_order[trigger_mask] = float(replenishment_qty)
                arrival_day[trigger_mask] = day + np.maximum(
                    1, lead_time_matrix[trigger_mask, day - 1]
                )
                orders_triggered[trigger_mask] += 1
                units_ordered[trigger_mask] += float(replenishment_qty)

    avg_stock = cumulative_stock / max(1, duration_days)

    return VectorizedSimulationTrace(
        ending_stock=stock,
        average_stock=avg_stock,
        min_stock=min_stock,
        unmet_demand=unmet_total,
        consumed_inventory=consumed_total,
        total_demand=np.sum(demand_matrix, axis=1),
        stockout_occurred=stockout_days > 0,
        stockout_days=stockout_days,
        orders_triggered=orders_triggered,
        units_ordered=units_ordered,
        units_received=units_received,
    )


def run_monte_carlo_simulation(
    product: Product,
    sim_input: MonteCarloInput,
) -> MonteCarloResult:
    """Execute a full stochastic Monte Carlo simulation for a product."""
    seed_used = (
        sim_input.random_seed
        if sim_input.random_seed is not None
        else int(np.random.SeedSequence().entropy % (2**31 - 1))
    )
    rng = np.random.default_rng(seed_used)

    demand_info = derive_demand_distribution(product, sim_input.demand_increase_pct)
    delay_info = derive_delay_uncertainty(product, sim_input.supplier_delay_days)

    replenishment_qty = compute_replenishment_qty(
        reorder_level=product.reorder_level,
        base_daily_demand=demand_info.base_daily_mean,
        lead_time_days=delay_info.base_lead_time_days,
    )

    demand_matrix, lead_time_matrix = generate_stochastic_matrices(
        iterations=sim_input.iterations,
        duration_days=sim_input.duration_days,
        demand_info=demand_info,
        delay_info=delay_info,
        rng=rng,
    )

    scheduled_incoming = get_pending_incoming_schedule(product, sim_input.duration_days)

    trace = execute_vectorized_inventory_simulation(
        initial_stock=product.available_stock,
        reorder_threshold=float(product.reorder_level),
        replenishment_qty=float(replenishment_qty),
        demand_matrix=demand_matrix,
        lead_time_matrix=lead_time_matrix,
        scheduled_incoming=scheduled_incoming,
    )

    stockout_count = int(np.sum(trace.stockout_occurred))
    stockout_prob = round(stockout_count / sim_input.iterations, 4)
    avg_unmet = round(float(np.mean(trace.unmet_demand)), 2)
    avg_remaining = round(float(np.mean(trace.ending_stock)), 2)
    avg_inv_level = round(float(np.mean(trace.average_stock)), 2)
    min_inventory = round(float(np.min(trace.min_stock)), 2)
    avg_consumed = round(float(np.mean(trace.consumed_inventory)), 2)
    avg_total_demand = round(float(np.mean(trace.total_demand)), 2)
    avg_stockout_days = round(float(np.mean(trace.stockout_days)), 2)
    max_stockout_days = int(np.max(trace.stockout_days))
    conditional_shortage_days = (
        round(float(np.mean(trace.stockout_days[trace.stockout_occurred])), 2)
        if stockout_count > 0
        else 0.0
    )
    service_level = (
        round(min(1.0, avg_consumed / avg_total_demand), 4)
        if avg_total_demand > 0.0
        else 1.0
    )

    best_idx = int(np.lexsort((-trace.ending_stock, trace.unmet_demand))[0])
    worst_idx = int(np.lexsort((trace.ending_stock, -trace.unmet_demand))[0])

    pct_levels = [5, 10, 25, 50, 75, 90, 95]
    rem_pcts = np.percentile(trace.ending_stock, pct_levels)
    unmet_pcts = np.percentile(trace.unmet_demand, pct_levels)
    cons_pcts = np.percentile(trace.consumed_inventory, pct_levels)

    percentiles = {
        f"p{p}": {
            "remaining_inventory": round(float(r), 2),
            "unmet_demand": round(float(u), 2),
            "inventory_consumption": round(float(c), 2),
        }
        for p, r, u, c in zip(pct_levels, rem_pcts, unmet_pcts, cons_pcts)
    }

    p95_outcome = (
        percentiles["p95"] if sim_input.iterations >= MIN_ITERATIONS_FOR_P95 else None
    )

    unit_cost = float(product.unit_price)
    median_unmet = percentiles["p50"]["unmet_demand"]
    p90_unmet = percentiles["p90"]["unmet_demand"]
    p95_unmet = percentiles["p95"]["unmet_demand"] if p95_outcome else None
    worst_unmet = round(float(trace.unmet_demand[worst_idx]), 2)

    financial_exposure = {
        "unit_acquisition_cost": round(unit_cost, 2),
        "average_unmet_demand_cost": round(avg_unmet * unit_cost, 2),
        "median_unmet_demand_cost": round(median_unmet * unit_cost, 2),
        "p90_unmet_demand_cost": round(p90_unmet * unit_cost, 2),
        "p95_unmet_demand_cost": round(p95_unmet * unit_cost, 2) if p95_unmet is not None else None,
        "worst_case_unmet_demand_cost": round(worst_unmet * unit_cost, 2),
        "average_ending_inventory_value": round(avg_remaining * unit_cost, 2),
        "formula": "unmet_demand_acquisition_cost = simulated_unmet_demand_units * product.unit_price",
        "cost_type": "simulated_exposure_at_acquisition_cost",
    }

    uses_fallback = demand_info.is_fallback or delay_info.is_fallback
    assumptions = [
        f"Iterations: {sim_input.iterations}; Simulation horizon: {sim_input.duration_days} days; Seed: {seed_used}.",
        f"Initial stock: {product.current_stock} units; Reorder threshold: {product.reorder_level} units; Batch size: {replenishment_qty} units.",
        demand_info.note,
        delay_info.note,
        "Daily demand samples are drawn from a non-negative normal distribution N(mean, std) clipped at 0.",
    ]
    if p95_outcome is None:
        assumptions.append(
            f"P95 outcome omitted because fewer than {MIN_ITERATIONS_FOR_P95} iterations were requested."
        )

    return MonteCarloResult(
        product_id=product.id,
        sku=product.sku,
        product_name=product.name,
        inputs=sim_input,
        seed_used=seed_used,
        demand_info=demand_info,
        delay_info=delay_info,
        replenishment_qty=replenishment_qty,
        stockout_probability=stockout_prob,
        stockout_frequency_count=stockout_count,
        stockout_frequency_rate=round(stockout_prob * 100.0, 2),
        service_level=service_level,
        average_stockout_days=avg_stockout_days,
        conditional_shortage_duration_days=conditional_shortage_days,
        max_stockout_days=max_stockout_days,
        average_unmet_demand=avg_unmet,
        average_remaining_inventory=avg_remaining,
        average_inventory_level=avg_inv_level,
        minimum_inventory=min_inventory,
        expected_inventory_consumption=avg_consumed,
        expected_total_demand=avg_total_demand,
        best_case_outcome={
            "remaining_inventory": round(float(trace.ending_stock[best_idx]), 2),
            "unmet_demand": round(float(trace.unmet_demand[best_idx]), 2),
            "inventory_consumption": round(float(trace.consumed_inventory[best_idx]), 2),
            "stockout_days": int(trace.stockout_days[best_idx]),
        },
        worst_case_outcome={
            "remaining_inventory": round(float(trace.ending_stock[worst_idx]), 2),
            "unmet_demand": round(float(trace.unmet_demand[worst_idx]), 2),
            "inventory_consumption": round(float(trace.consumed_inventory[worst_idx]), 2),
            "stockout_days": int(trace.stockout_days[worst_idx]),
        },
        median_outcome=percentiles["p50"],
        p90_outcome=percentiles["p90"],
        p95_outcome=p95_outcome,
        percentiles=percentiles,
        estimated_financial_exposure=financial_exposure,
        uses_fallback_assumptions=uses_fallback,
        assumptions=assumptions,
    )
