"""
WhatsApp alert sender using Twilio.

Saved as alerts/twilio_whatsapp.py. services.py imports send_whatsapp_alert from here.

If TWILIO_CONTENT_SID is set, the message is sent as that approved template
(needed for the Twilio trial/sandbox sender). Otherwise free text is sent.
"""
import json
import logging
import os

from twilio.base.exceptions import TwilioRestException
from twilio.rest import Client

from alerts.models import NotificationPreference, WhatsAppMessageLog

logger = logging.getLogger(__name__)


def send_whatsapp_alert(alert, user) -> WhatsAppMessageLog:
    """
    Send a stock alert to the owner's WhatsApp through Twilio.

    Logs:
      SKIPPED   - user has not opted in or has no phone number
      TEST_MODE - Twilio keys are missing (nothing is sent)
      SENT      - Twilio accepted the message (delivery is not confirmed yet)
      FAILED    - Twilio returned an error
    """
    pref = NotificationPreference.objects.filter(user=user).first()
    if not pref or not pref.whatsapp_opt_in or not pref.whatsapp_phone.strip():
        return WhatsAppMessageLog.objects.create(
            alert=alert,
            recipient_phone=(pref.whatsapp_phone if pref else ""),
            template_name="twilio_text",
            payload_summary=alert.title,
            status=WhatsAppMessageLog.STATUS_SKIPPED,
            error_message="Recipient has not opted in or phone number is blank.",
        )

    account_sid = os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
    auth_token = os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
    from_number = os.environ.get("TWILIO_WHATSAPP_FROM", "").strip()
    content_sid = os.environ.get("TWILIO_CONTENT_SID", "").strip()
    message_text = f"[{alert.severity}] {alert.title}\n{alert.recommended_action}"[:1500]

    if not account_sid or not auth_token or not from_number:
        return WhatsAppMessageLog.objects.create(
            alert=alert,
            recipient_phone=pref.whatsapp_phone,
            template_name="twilio_text",
            payload_summary=message_text,
            status=WhatsAppMessageLog.STATUS_TEST_MODE,
            error_message="TWILIO_ACCOUNT_SID / TWILIO_AUTH_TOKEN / TWILIO_WHATSAPP_FROM not configured (test mode).",
        )

    # Twilio wants whatsapp:+<digits>, for example whatsapp:+918983376954
    digits = "".join(ch for ch in pref.whatsapp_phone if ch.isdigit())
    to_number = f"whatsapp:+{digits}"

    kwargs = {"from_": from_number, "to": to_number}
    if content_sid:
        # Template variables: {{1}} = alert title, {{2}} = recommended action.
        kwargs["content_sid"] = content_sid
        kwargs["content_variables"] = json.dumps({
            "1": alert.title[:60],
            "2": (alert.recommended_action or "Check SupplySage AI")[:60],
        })
    else:
        kwargs["body"] = message_text

    try:
        client = Client(account_sid, auth_token)
        client.messages.create(**kwargs)
    except TwilioRestException as exc:
        logger.warning("Twilio WhatsApp error %s: %s", exc.code, exc.msg)
        return WhatsAppMessageLog.objects.create(
            alert=alert,
            recipient_phone=pref.whatsapp_phone,
            template_name="twilio_text",
            payload_summary=message_text,
            status=WhatsAppMessageLog.STATUS_FAILED,
            http_status=exc.status,
            error_message=f"Twilio {exc.code}: {exc.msg}"[:240],
        )
    except Exception as exc:
        logger.warning("Twilio WhatsApp request failed: %s", exc)
        return WhatsAppMessageLog.objects.create(
            alert=alert,
            recipient_phone=pref.whatsapp_phone,
            template_name="twilio_text",
            payload_summary=message_text,
            status=WhatsAppMessageLog.STATUS_FAILED,
            error_message=str(exc)[:240],
        )

    return WhatsAppMessageLog.objects.create(
        alert=alert,
        recipient_phone=pref.whatsapp_phone,
        template_name="twilio_text",
        payload_summary=message_text,
        status=WhatsAppMessageLog.STATUS_SENT,
    )
