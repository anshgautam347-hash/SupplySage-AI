"""Alert generation. The same alert is not repeated within a cooldown period."""
from datetime import timedelta
from typing import Any, Dict, Optional

from django.utils import timezone

from risk_management.services import assess_all_products

from .models import Alert

DEFAULT_COOLDOWN_HOURS = 24


def create_alert_with_dedupe(
    *,
    title: str,
    alert_type: str,
    severity: str,
    description: str,
    dedupe_key: str = "",
    cooldown_hours: int = DEFAULT_COOLDOWN_HOURS,
    recommended_action: str = "",
    workspace=None,
    product=None,
    supplier=None,
    supporting_metrics: Optional[Dict[str, Any]] = None,
    responsible_user=None,
) -> Optional[Alert]:
    """Create an Alert unless an identical dedupe_key exists within cooldown window."""
    if workspace is None and product is not None:
        workspace = product.workspace
    if dedupe_key:
        cutoff = timezone.now() - timedelta(hours=cooldown_hours)
        qs = Alert.objects.filter(dedupe_key=dedupe_key, created_at__gte=cutoff)
        if workspace is not None:
            qs = qs.filter(workspace=workspace)
        if qs.exists():
            return None

    return Alert.objects.create(
        workspace=workspace,
        title=title,
        alert_type=alert_type,
        severity=severity,
        description=description,
        dedupe_key=dedupe_key,
        recommended_action=recommended_action,
        product=product,
        supplier=supplier,
        supporting_metrics=supporting_metrics or {},
        responsible_user=responsible_user,
    )


def generate_inventory_risk_alerts(workspace=None) -> int:
    """Scan products and generate deduplicated alerts for High Risk / excess items."""
    created = 0
    for a in assess_all_products(workspace=workspace):
        if a.risk_level == "High":
            alert = create_alert_with_dedupe(
                workspace=a.product.workspace,
                title=f"Critical Stock Risk: {a.product.name} ({a.product.sku})",
                alert_type=Alert.TYPE_CRITICAL_STOCK,
                severity=Alert.SEVERITY_HIGH,
                dedupe_key=f"critical_stock:{a.product.id}",
                description=a.explanation,
                recommended_action=a.suggested_actions[0] if a.suggested_actions else "Review reorder quantity.",
                product=a.product,
                supplier=a.product.supplier,
                supporting_metrics={
                    "current_stock": a.product.current_stock,
                    "reorder_level": a.product.reorder_level,
                    "days_of_inventory_remaining": a.days_of_inventory_remaining,
                    "supplier_lead_time_days": a.product.supplier_lead_time_days,
                },
            )
            if alert:
                created += 1
        elif a.is_excess_stock:
            alert = create_alert_with_dedupe(
                workspace=a.product.workspace,
                title=f"Excess Inventory: {a.product.name} ({a.product.sku})",
                alert_type=Alert.TYPE_EXCESS_INVENTORY,
                severity=Alert.SEVERITY_LOW,
                dedupe_key=f"excess_stock:{a.product.id}",
                description=a.explanation,
                recommended_action="Review holding costs and pause manual reorder reviews.",
                product=a.product,
                supplier=a.product.supplier,
                supporting_metrics={
                    "current_stock": a.product.current_stock,
                    "days_of_inventory_remaining": a.days_of_inventory_remaining,
                },
            )
            if alert:
                created += 1

    from suppliers.services import get_all_supplier_performance

    for perf in get_all_supplier_performance(workspace=workspace):
        if perf.has_historical_deliveries and (
            (perf.on_time_delivery_rate is not None and perf.on_time_delivery_rate < 75.0)
            or (perf.fulfillment_rate is not None and perf.fulfillment_rate < 85.0)
        ):
            alert = create_alert_with_dedupe(
                workspace=perf.supplier.workspace,
                title=f"Supplier Performance Deterioration: {perf.supplier.name}",
                alert_type=Alert.TYPE_SUPPLIER_RISK,
                severity=Alert.SEVERITY_MEDIUM,
                dedupe_key=f"supplier_perf:{perf.supplier.id}",
                description=(
                    f"Measured across {perf.total_orders} order(s): "
                    f"{perf.on_time_delivery_rate}% on-time, {perf.fulfillment_rate}% fulfillment."
                ),
                recommended_action="Review alternative suppliers or adjust planning lead times.",
                supplier=perf.supplier,
                supporting_metrics={
                    "on_time_delivery_rate": perf.on_time_delivery_rate,
                    "fulfillment_rate": perf.fulfillment_rate,
                    "late_deliveries": perf.late_deliveries,
                },
            )
            if alert:
                created += 1
    return created
