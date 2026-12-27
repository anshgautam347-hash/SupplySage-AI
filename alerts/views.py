import os

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from workspaces.services import get_user_workspace

from .models import Alert, NotificationPreference, WhatsAppMessageLog
from .services import generate_inventory_risk_alerts, send_whatsapp_alert


@login_required
def alert_centre(request):
    """Display deduplicated alerts scoped strictly to the user's workspace."""
    workspace = get_user_workspace(request.user)
    severity = request.GET.get("severity", "").strip()
    alerts_qs = Alert.objects.select_related("product", "supplier", "acknowledged_by").filter(
        workspace=workspace
    )
    if severity in (Alert.SEVERITY_HIGH, Alert.SEVERITY_MEDIUM, Alert.SEVERITY_LOW):
        alerts_qs = alerts_qs.filter(severity=severity)

    base_qs = Alert.objects.filter(workspace=workspace)
    counts = {
        "total": base_qs.count(),
        "unread": base_qs.filter(is_read=False).count(),
        "high": base_qs.filter(severity=Alert.SEVERITY_HIGH, is_acknowledged=False).count(),
        "acknowledged": base_qs.filter(is_acknowledged=True).count(),
    }

    return render(
        request,
        "alerts/alert_centre.html",
        {
            "alerts": alerts_qs[:50],
            "counts": counts,
            "severity": severity,
            "active_nav": "alerts",
        },
    )


@login_required
@require_POST
def scan_alerts(request):
    workspace = get_user_workspace(request.user)
    created = generate_inventory_risk_alerts(workspace=workspace)
    messages.success(request, f"Alert scan complete: {created} new alert(s) created (duplicates suppressed).")
    return redirect("alerts:centre")


@login_required
@require_POST
def acknowledge_alert(request, pk):
    workspace = get_user_workspace(request.user)
    alert = get_object_or_404(Alert.objects.filter(workspace=workspace), pk=pk)
    alert.is_read = True
    alert.is_acknowledged = True
    alert.acknowledged_by = request.user
    alert.save(update_fields=["is_read", "is_acknowledged", "acknowledged_by"])
    messages.success(request, f"Alert '{alert.title}' acknowledged.")
    return redirect("alerts:centre")


@login_required
@require_POST
def send_alert_whatsapp(request, pk):
    workspace = get_user_workspace(request.user)
    alert = get_object_or_404(Alert.objects.filter(workspace=workspace), pk=pk)
    log = send_whatsapp_alert(alert, request.user)
    if log.status == WhatsAppMessageLog.STATUS_SENT:
        messages.success(request, f"WhatsApp notification sent to {log.recipient_phone}.")
    elif log.status == WhatsAppMessageLog.STATUS_TEST_MODE:
        messages.info(request, "WhatsApp Cloud API credentials not configured. Recorded in TEST MODE (not sent).")
    elif log.status == WhatsAppMessageLog.STATUS_SKIPPED:
        messages.warning(request, "Skipped: opt in and save a WhatsApp phone number in preferences first.")
    else:
        messages.error(request, f"WhatsApp delivery failed: {log.error_message}")
    return redirect("alerts:centre")


@login_required
def notification_preferences(request):
    workspace = get_user_workspace(request.user)
    pref, _ = NotificationPreference.objects.get_or_create(user=request.user)
    if request.method == "POST":
        pref.whatsapp_phone = request.POST.get("whatsapp_phone", "").strip()
        pref.whatsapp_opt_in = request.POST.get("whatsapp_opt_in") == "on"
        pref.notify_critical_stock = request.POST.get("notify_critical_stock") == "on"
        pref.notify_delayed_shipments = request.POST.get("notify_delayed_shipments") == "on"
        pref.notify_approvals = request.POST.get("notify_approvals") == "on"
        pref.save()
        messages.success(request, "Notification preferences updated.")
        return redirect("alerts:preferences")

    whatsapp_configured = bool(
        os.environ.get("WHATSAPP_ACCESS_TOKEN", "").strip()
        and os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "").strip()
    )
    logs = WhatsAppMessageLog.objects.select_related("alert").filter(alert__workspace=workspace)[:20]
    return render(
        request,
        "alerts/preferences.html",
        {
            "pref": pref,
            "logs": logs,
            "whatsapp_configured": whatsapp_configured,
            "active_nav": "alerts",
        },
    )
