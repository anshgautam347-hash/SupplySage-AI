"""
Alert generation with cooldown deduplication and official Meta WhatsApp Business
Platform Cloud API client (falls back to TEST_MODE when credentials are unset).
"""
import json
import logging
import os
import urllib.error
import urllib.request
from datetime import timedelta
from typing import Any, Dict, Optional

from django.utils import timezone

from risk_management.services import assess_all_products

from .models import Alert, NotificationPreference, WhatsAppMessageLog

logger = logging.getLogger(__name__)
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


def send_whatsapp_alert(alert: Alert, user) -> WhatsAppMessageLog:
    """
    Send an approved template message via the official Meta WhatsApp Cloud API.
    If recipient lacks opt-in, logs SKIPPED.
    If WHATSAPP_ACCESS_TOKEN or WHATSAPP_PHONE_NUMBER_ID is unset, logs TEST_MODE
    (never claims a message was actually delivered).
    """
    pref = NotificationPreference.objects.filter(user=user).first()
    if not pref or not pref.whatsapp_opt_in or not pref.whatsapp_phone.strip():
        return WhatsAppMessageLog.objects.create(
            alert=alert,
            recipient_phone=(pref.whatsapp_phone if pref else ""),
            template_name="supplysage_alert",
            payload_summary=alert.title,
            status=WhatsAppMessageLog.STATUS_SKIPPED,
            error_message="Recipient has not opted in or phone number is blank.",
        )

    token = os.environ.get("WHATSAPP_ACCESS_TOKEN", "").strip()
    phone_id = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "").strip()
    template_name = os.environ.get("WHATSAPP_TEMPLATE_NAME", "supplysage_alert").strip()

    if not token or not phone_id:
        return WhatsAppMessageLog.objects.create(
            alert=alert,
            recipient_phone=pref.whatsapp_phone,
            template_name=template_name,
            payload_summary=f"[{alert.severity}] {alert.title}: {alert.recommended_action}",
            status=WhatsAppMessageLog.STATUS_TEST_MODE,
            error_message="WHATSAPP_ACCESS_TOKEN / WHATSAPP_PHONE_NUMBER_ID not configured (test mode).",
        )

    # Meta wants digits only, for example 918983376954 (no +, spaces or dashes).
    to_number = "".join(ch for ch in pref.whatsapp_phone if ch.isdigit())

    template_payload = {
        "name": template_name,
        "language": {"code": "en_US"},
    }
    # Only templates that have variables (like {{1}}) need components.
    # Set WHATSAPP_TEMPLATE_VARS=1 in .env for such templates. hello_world takes none.
    if os.environ.get("WHATSAPP_TEMPLATE_VARS", "0").strip() == "1":
        template_payload["components"] = [
            {
                "type": "body",
                "parameters": [
                    {"type": "text", "text": alert.severity},
                    {"type": "text", "text": alert.title[:100]},
                    {"type": "text", "text": alert.recommended_action[:150] or "Review in SupplySage AI"},
                ],
            }
        ]

    url = f"https://graph.facebook.com/v20.0/{phone_id}/messages"
    body = json.dumps(
        {
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "template",
            "template": template_payload,
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return WhatsAppMessageLog.objects.create(
                alert=alert,
                recipient_phone=pref.whatsapp_phone,
                template_name=template_name,
                payload_summary=alert.title,
                status=WhatsAppMessageLog.STATUS_SENT,
                http_status=resp.status,
            )
    except urllib.error.HTTPError as exc:
        # Read Meta's reason so the delivery log shows it, not just the status code.
        try:
            meta_detail = exc.read().decode("utf-8", errors="replace")
        except Exception:
            meta_detail = ""
        logger.warning("WhatsApp Cloud API HTTP error %s: %s", exc.code, meta_detail)
        return WhatsAppMessageLog.objects.create(
            alert=alert,
            recipient_phone=pref.whatsapp_phone,
            template_name=template_name,
            payload_summary=alert.title,
            status=WhatsAppMessageLog.STATUS_FAILED,
            http_status=exc.code,
            error_message=f"HTTP {exc.code}: {meta_detail}"[:240],
        )
    except Exception as exc:
        logger.warning("WhatsApp Cloud API request failed: %s", exc)
        return WhatsAppMessageLog.objects.create(
            alert=alert,
            recipient_phone=pref.whatsapp_phone,
            template_name=template_name,
            payload_summary=alert.title,
            status=WhatsAppMessageLog.STATUS_FAILED,
            error_message=str(exc)[:240],
        )

from alerts.twilio_whatsapp import send_whatsapp_alert  # Twilio sender (replaces the old Meta one above)

from alerts.twilio_whatsapp import send_whatsapp_alert  # Twilio sender (replaces the old Meta one above)
