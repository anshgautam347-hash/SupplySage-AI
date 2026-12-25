"""
Logistics services: delivery-delay impact analysis and clearly labelled
route-planning alternatives (no fabricated live GPS or traffic data).
"""
from dataclasses import dataclass
from typing import List, Optional

from django.utils import timezone

from .models import Shipment


@dataclass
class DelayImpactResult:
    """Shortage exposure analysis when a shipment is delayed."""

    shipment: Shipment
    product_sku: str
    product_name: str
    available_stock: int
    daily_demand: float
    days_until_arrival: int
    stock_cover_days: Optional[float]
    estimated_shortage_units: float
    causes_stockout_risk: bool
    recommended_action: str


@dataclass
class RouteOption:
    """Deterministic route-planning alternative (fallback when external routing API is unset)."""

    name: str
    mode: str
    estimated_transit_days: int
    relative_cost_tier: str
    assumptions: str


def analyze_shipment_delay_impact(shipment: Shipment) -> DelayImpactResult:
    """Calculate whether a shipment's expected arrival creates stockout risk."""
    product = shipment.purchase_order.product
    daily_demand = max(0.0, float(product.average_daily_demand))
    available = product.available_stock

    today = timezone.localdate()
    days_until_arrival = max(0, (shipment.expected_arrival_date - today).days)
    stock_cover = round(available / daily_demand, 1) if daily_demand > 0 else None

    projected_demand_until_arrival = daily_demand * days_until_arrival
    shortage = round(max(0.0, projected_demand_until_arrival - available), 1)
    causes_risk = shortage > 0 or (stock_cover is not None and stock_cover <= days_until_arrival)

    if causes_risk:
        action = (
            f"Expedite carrier delivery or review emergency sourcing for {product.sku} "
            f"(est. shortage: {shortage:.1f} units before arrival)."
        )
    else:
        action = "Current available stock covers projected demand until expected arrival."

    return DelayImpactResult(
        shipment=shipment,
        product_sku=product.sku,
        product_name=product.name,
        available_stock=available,
        daily_demand=daily_demand,
        days_until_arrival=days_until_arrival,
        stock_cover_days=stock_cover,
        estimated_shortage_units=shortage,
        causes_stockout_risk=causes_risk,
        recommended_action=action,
    )


def plan_route_options(origin: str, destination: str) -> List[RouteOption]:
    """
    Provide clearly labelled fallback route comparisons (no live traffic/GPS data).
    Can be swapped with an external routing API (e.g. OSRM/Mapbox) via env config later.
    """
    origin_clean = (origin or "Origin").strip()
    dest_clean = (destination or "Destination").strip()
    return [
        RouteOption(
            name=f"Standard Freight ({origin_clean} -> {dest_clean})",
            mode="Ground / Ocean Freight",
            estimated_transit_days=10,
            relative_cost_tier="Low",
            assumptions="Fallback planning template; live carrier transit & traffic API not configured.",
        ),
        RouteOption(
            name=f"Expedited Regional ({origin_clean} -> {dest_clean})",
            mode="Priority Ground / Express",
            estimated_transit_days=5,
            relative_cost_tier="Medium",
            assumptions="Fallback planning template; verify quoted rates and carrier capacity manually.",
        ),
        RouteOption(
            name=f"Air Express ({origin_clean} -> {dest_clean})",
            mode="Air Freight",
            estimated_transit_days=2,
            relative_cost_tier="High",
            assumptions="Fallback planning template for critical shortage mitigation only.",
        ),
    ]
