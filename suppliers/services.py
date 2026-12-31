"""
Supplier Performance Intelligence service.

Calculates measured historical delivery metrics strictly from SupplierDeliveryRecord.
Does NOT blend configured reliability scores into measured historical metrics.
"""
from dataclasses import dataclass
from typing import List, Optional

from .models import Supplier, SupplierDeliveryRecord


@dataclass
class SupplierPerformanceMetrics:
    """Measured historical delivery performance for one supplier."""

    supplier: Supplier
    has_historical_deliveries: bool
    total_orders: int
    late_deliveries: int
    incomplete_deliveries: int
    on_time_delivery_rate: Optional[float]  # 0..100 %
    average_delivery_delay: Optional[float]  # days (negative = early)
    fulfillment_rate: Optional[float]       # 0..100 %
    total_ordered_units: int
    total_received_units: int
    total_rejected_units: int
    performance_label: str
    badge_class: str


def calculate_supplier_performance(
    supplier: Supplier,
    records: Optional[List[SupplierDeliveryRecord]] = None,
) -> SupplierPerformanceMetrics:
    """Compute measured KPIs strictly from actual SupplierDeliveryRecord rows."""
    if records is None:
        records = list(SupplierDeliveryRecord.objects.filter(supplier=supplier))

    total_orders = len(records)
    if total_orders == 0:
        return SupplierPerformanceMetrics(
            supplier=supplier,
            has_historical_deliveries=False,
            total_orders=0,
            late_deliveries=0,
            incomplete_deliveries=0,
            on_time_delivery_rate=None,
            average_delivery_delay=None,
            fulfillment_rate=None,
            total_ordered_units=0,
            total_received_units=0,
            total_rejected_units=0,
            performance_label="No Delivery History",
            badge_class="neutral",
        )

    on_time_count = 0
    late_count = 0
    incomplete_count = 0
    delays: List[int] = []
    total_ordered = 0
    total_received = 0
    total_rejected = 0

    for rec in records:
        total_ordered += rec.ordered_quantity
        total_received += rec.received_quantity
        total_rejected += rec.rejected_quantity
        if rec.actual_delivery_date is not None:
            delay = (rec.actual_delivery_date - rec.promised_delivery_date).days
            delays.append(delay)
            if delay <= 0:
                on_time_count += 1
            else:
                late_count += 1
        if rec.received_quantity < rec.ordered_quantity:
            incomplete_count += 1

    dated_count = len(delays)
    on_time_rate = round((on_time_count / dated_count) * 100.0, 1) if dated_count > 0 else None
    avg_delay = round(sum(delays) / dated_count, 1) if dated_count > 0 else None
    fulfillment_rate = (
        round(min(100.0, (total_received / total_ordered) * 100.0), 1)
        if total_ordered > 0
        else None
    )

    if on_time_rate is not None and on_time_rate >= 90 and (fulfillment_rate or 0) >= 95:
        label = "Consistent"
        badge = "success"
    elif (on_time_rate is not None and on_time_rate < 75) or (fulfillment_rate is not None and fulfillment_rate < 85):
        label = "High Risk"
        badge = "danger"
    else:
        label = "Watch"
        badge = "warning"

    return SupplierPerformanceMetrics(
        supplier=supplier,
        has_historical_deliveries=True,
        total_orders=total_orders,
        late_deliveries=late_count,
        incomplete_deliveries=incomplete_count,
        on_time_delivery_rate=on_time_rate,
        average_delivery_delay=avg_delay,
        fulfillment_rate=fulfillment_rate,
        total_ordered_units=total_ordered,
        total_received_units=total_received,
        total_rejected_units=total_rejected,
        performance_label=label,
        badge_class=badge,
    )


def get_all_supplier_performance(workspace=None) -> List[SupplierPerformanceMetrics]:
    """
    Return performance metrics for all suppliers, best first: measured on-time rate, then,
    where nothing has been delivered yet, the reliability score that was entered.
    """
    qs = Supplier.objects.prefetch_related("delivery_records").all()
    if workspace is not None:
        qs = qs.filter(workspace=workspace)
    suppliers = list(qs)
    metrics = [
        calculate_supplier_performance(s, list(s.delivery_records.all()))
        for s in suppliers
    ]
    metrics.sort(
        key=lambda m: (
            0 if m.has_historical_deliveries else 1,
            -(m.on_time_delivery_rate if m.on_time_delivery_rate is not None else -1),
            -float(m.supplier.reliability_score),
            m.supplier.average_delivery_time,
            m.supplier.name,
        )
    )
    return metrics
