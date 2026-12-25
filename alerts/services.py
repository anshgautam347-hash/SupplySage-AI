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
    product=None,
    supplier=None,
    supporting_metrics: Optional[Dict[str, Any]] = None,
    responsible_user=None,
) -> Optional[Alert]:
    """Create an Alert unless an identical dedupe_key exists within cooldown window."""
    if dedupe_key:
        cutoff = timezone.now() - timedelta(hours=cooldown_hours)
        if Alert.objects.filter(dedupe_key=dedupe_key, created_at__gte=cutoff).exists():
            return None

    return Alert.objects.create(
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


def generate_inventory_risk_alerts() -> int:
    """Scan products and generate deduplicated alerts for High Risk / excess items."""
    created = 0
    for a in assess_all_products():
        if a.risk_level == "High":
            alert = create_alert_with_dedupe(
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

    url = f"https://graph.facebook.com/v20.0/{phone_id}/messages"
    body = json.dumps(
        {
            "messaging_product": "whatsapp",
            "to": pref.whatsapp_phone.lstrip("+"),
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": "en_US"},
                "components": [
                    {
                        "type": "body",
                        "parameters": [
                            {"type": "text", "text": alert.severity},
                            {"type": "text", "text": alert.title[:100]},
                            {"type": "text", "text": alert.recommended_action[:150] or "Review in SupplySage AI"},
                        ],
                    }
                ],
            },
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
        logger.warning("WhatsApp Cloud API HTTP error %s", exc.code)
        return WhatsAppMessageLog.objects.create(
            alert=alert,
            recipient_phone=pref.whatsapp_phone,
            template_name=template_name,
            payload_summary=alert.title,
            status=WhatsAppMessageLog.STATUS_FAILED,
            http_status=exc.code,
            error_message=f"HTTP {exc.code}",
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
