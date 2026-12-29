"""
Inbound WhatsApp questions from Twilio (for example: "when will Sensor run out?").
Answers come straight from the database (no Gemini call) so the reply is fast.
"""
from xml.sax.saxutils import escape

from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from alerts.models import NotificationPreference
from dashboard.demo_tools import user_workspace
from inventory.models import Product


def _digits(value):
    return "".join(ch for ch in (value or "") if ch.isdigit())


def _reply(text):
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<Response><Message>{escape(text)}</Message></Response>"
    )
    return HttpResponse(xml, content_type="text/xml")


@csrf_exempt
@require_POST
def whatsapp_inbound(request):
    sender = _digits(request.POST.get("From", ""))
    text = (request.POST.get("Body", "") or "").strip().lower()

    pref = None
    for candidate in NotificationPreference.objects.select_related("user"):
        if _digits(candidate.whatsapp_phone) == sender:
            pref = candidate
            break
    if pref is None:
        return _reply(
            "This number is not linked to a SupplySage account. "
            "Add your WhatsApp number in Notification preferences."
        )

    products = list(Product.objects.filter(workspace=user_workspace(pref.user)))
    match = next((p for p in products if p.name.lower() in text), None)
    if match is None:
        names = ", ".join(p.name for p in products[:10]) or "no products yet"
        return _reply(f"Ask about a product by name, for example: when will Sensor run out? Products: {names}")

    stock = match.current_stock
    demand = float(match.average_daily_demand or 0)
    if stock <= 0:
        msg = f"{match.name} is OUT OF STOCK. Reorder now (reorder level {match.reorder_level})."
    elif demand <= 0:
        msg = f"{match.name}: {stock} in stock. No daily demand recorded yet."
    else:
        days = stock / demand
        msg = (
            f"{match.name}: {stock} in stock. At the current rate it runs out in about "
            f"{days:.0f} days. Reorder level is {match.reorder_level}."
        )
    return _reply(msg)
