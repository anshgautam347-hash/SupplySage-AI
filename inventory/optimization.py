"""
Inventory optimization calculations: days of inventory remaining, lead-time demand,
safety stock, dynamic reorder point, Economic Order Quantity (EOQ), and excess /
slow-moving classification.
"""
import math
from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np

from forecasting.models import DemandRecord
from forecasting.services import generate_demand_forecast
from inventory.models import Product

DEFAULT_ANNUAL_HOLDING_RATE = 0.20  # 20% of unit acquisition cost per year
DEFAULT_ORDERING_COST = 50.0        # Assumed fixed administrative cost per PO ($)
DEFAULT_Z_SCORE = 1.65              # ~95% cycle service level heuristic


@dataclass
class InventoryOptimizationResult:
    """Computed inventory optimization metrics for a single product."""

    product: Product
    physical_stock: int
    reserved_stock: int
    available_stock: int
    in_transit_stock: int
    effective_daily_demand: float
    demand_std: float
    has_sufficient_demand_history: bool
    history_record_count: int
    days_of_inventory_remaining: Optional[float]
    lead_time_demand: float
    safety_stock: float
    dynamic_reorder_point: float
    eoq: Optional[int]
    recommended_order_quantity: int
    needs_replenishment: bool
    is_excess_inventory: bool
    is_slow_moving: bool
    assumptions: List[str] = field(default_factory=list)
    explanation: str = ""


def calculate_inventory_optimization(
    product: Product,
    *,
    z_score: float = DEFAULT_Z_SCORE,
    annual_holding_rate: float = DEFAULT_ANNUAL_HOLDING_RATE,
    ordering_cost: float = DEFAULT_ORDERING_COST,
    preloaded_records: Optional[List[tuple]] = None,
) -> InventoryOptimizationResult:
    """Calculate dynamic ROP, safety stock, EOQ, and replenishment need."""
    if preloaded_records is None:
        preloaded_records = list(
            DemandRecord.objects.filter(product=product)
            .order_by("date")
            .values_list("date", "units_demanded")
        )

    n_records = len(preloaded_records)
    has_history = n_records >= 3
    configured_avg = max(0.0, float(product.average_daily_demand))

    forecast = generate_demand_forecast(
        product,
        horizon_days=7,
        prefer_ml=True,
        preloaded_records=preloaded_records,
    )

    if has_history:
        vals = np.array([float(r[1]) for r in preloaded_records], dtype=float)
        emp_mean = float(np.mean(vals))
        emp_std = float(np.std(vals, ddof=1)) if n_records > 1 else 0.0
        base_demand = emp_mean if emp_mean > 0 else configured_avg
        demand_std = emp_std if emp_mean > 0 else configured_avg * 0.15
    else:
        base_demand = configured_avg
        demand_std = configured_avg * 0.15

    if forecast.has_sufficient_data:
        effective_daily_demand = max(base_demand, forecast.forecast_daily_avg)
    else:
        effective_daily_demand = base_demand

    effective_daily_demand = round(effective_daily_demand, 2)
    demand_std = round(demand_std, 2)

    lead_time = max(1, int(product.supplier_lead_time_days))
    lead_time_demand = round(effective_daily_demand * lead_time, 1)
    safety_stock = round(z_score * demand_std * math.sqrt(lead_time), 1)
    dynamic_rop = round(lead_time_demand + safety_stock, 1)

    available = product.available_stock
    in_transit = product.in_transit_stock
    inventory_position = available + in_transit

    days_remaining: Optional[float] = (
        round(available / effective_daily_demand, 1)
        if effective_daily_demand > 0
        else None
    )

    # EOQ = sqrt(2 * D * S / H) where H = annual_holding_rate * unit_price
    annual_demand = effective_daily_demand * 365.0
    unit_cost = float(product.unit_price)
    holding_cost_per_unit_yr = unit_cost * annual_holding_rate
    if annual_demand > 0 and holding_cost_per_unit_yr > 0:
        eoq = max(1, int(round(math.sqrt((2.0 * annual_demand * ordering_cost) / holding_cost_per_unit_yr))))
    else:
        eoq = None

    needs_replenishment = (
        effective_daily_demand > 0
        and inventory_position <= max(float(product.reorder_level), dynamic_rop)
    )

    if needs_replenishment:
        target_position = dynamic_rop + (eoq if eoq is not None else max(lead_time_demand, product.reorder_level))
        recommended_qty = max(1, int(round(target_position - inventory_position)))
    else:
        recommended_qty = 0

    is_excess = days_remaining is not None and days_remaining > 90
    is_slow_moving = effective_daily_demand < 1.0 and product.current_stock > 20

    assumptions = [
        f"Service factor z={z_score} applied to demand variability over {lead_time}-day lead time.",
        f"EOQ assumes fixed ordering cost ${ordering_cost:.2f}/PO and {annual_holding_rate:.0%} annual holding rate.",
    ]
    if not has_history:
        assumptions.append(
            f"Only {n_records} historical demand record(s) found; using configured average_daily_demand with 15% fallback CV."
        )

    if needs_replenishment:
        explanation = (
            f"Inventory position ({inventory_position} = {available} available + {in_transit} in-transit) "
            f"is at or below dynamic reorder point ({dynamic_rop:.1f} = {lead_time_demand:.1f} lead-time demand + "
            f"{safety_stock:.1f} safety stock). Recommend ordering ~{recommended_qty} units."
        )
    elif is_excess:
        explanation = (
            f"Available stock covers ~{days_remaining} days (>90 days); no replenishment recommended."
        )
    else:
        explanation = (
            f"Inventory position ({inventory_position} units) exceeds dynamic reorder point ({dynamic_rop:.1f} units)."
        )

    return InventoryOptimizationResult(
        product=product,
        physical_stock=product.current_stock,
        reserved_stock=product.reserved_stock,
        available_stock=available,
        in_transit_stock=in_transit,
        effective_daily_demand=effective_daily_demand,
        demand_std=demand_std,
        has_sufficient_demand_history=has_history,
        history_record_count=n_records,
        days_of_inventory_remaining=days_remaining,
        lead_time_demand=lead_time_demand,
        safety_stock=safety_stock,
        dynamic_reorder_point=dynamic_rop,
        eoq=eoq,
        recommended_order_quantity=recommended_qty,
        needs_replenishment=needs_replenishment,
        is_excess_inventory=is_excess,
        is_slow_moving=is_slow_moving,
        assumptions=assumptions,
        explanation=explanation,
    )
