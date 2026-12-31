"""The Supplier Message page: paste a message, see what it does to the stock, act on it."""
import json
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from ai_copilot import language, supplier_message
from ai_copilot.language import tr
from inventory.models import Product
from procurement.services import create_purchase_order
from suppliers.models import Supplier
from workspaces.services import get_user_workspace

MAX_TEXT = 4000
MAX_PHOTO_BYTES = 4_000_000


def _photo_type(data):
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _shown_in(message_language):
    """Results are written in Marathi for a Marathi message, otherwise in English."""
    return language.MARATHI if message_language == "mr" else language.ENGLISH


def _problem(text, status=400):
    return JsonResponse({"error": text}, status=status)


def _json(request):
    try:
        body = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return {}
    return body if isinstance(body, dict) else {}


def _whole(value, low, high):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if low <= number <= high else None


def _result(found, workspace):
    """The stock effect, or a question about the detail that is still missing."""
    event = found["event"]
    supplier = Supplier.objects.filter(workspace=workspace, pk=found["supplier_id"]).first() if found["supplier_id"] else None
    if event == "other":
        return {"headline": tr("This message does not change your stock plan."), "items": []}
    if supplier is None:
        return {"ask": "supplier", "headline": tr("Which supplier sent this?"), "items": []}
    if event == "delay" and not found["days"]:
        return {"ask": "days", "headline": tr("How many days late will it be?"), "items": []}
    if event == "price_change" and not found["percent"]:
        return {"ask": "percent", "headline": tr("By how many percent does the price change?"), "items": []}
    return supplier_message.work_out(event, supplier, workspace, found["days"], found["percent"], found["skus"])


@login_required
def message_page(request):
    workspace = get_user_workspace(request.user)
    return render(request, "ai_copilot/supplier_message.html", {
        "suppliers": Supplier.objects.filter(workspace=workspace).order_by("name"),
        "examples": supplier_message.examples(workspace),
        "active_nav": "supplier_message",
    })


@login_required
@require_POST
def message_read(request):
    workspace = get_user_workspace(request.user)
    text = request.POST.get("text", "").strip()[:MAX_TEXT]
    photo, image = request.FILES.get("photo"), None
    if photo:
        if photo.size > MAX_PHOTO_BYTES:
            return _problem("That photo is too big. Please use one under 4 MB.", 413)
        data = photo.read()
        kind = _photo_type(data)
        if kind is None:
            return _problem("Please add a JPG, PNG or WebP photo.")
        image = (data, kind)
    if not text and not image:
        return _problem("Paste a message or add a photo first.")
    try:
        found = supplier_message.read_message(text, workspace, image)
    except RuntimeError:
        return _problem("I can't reach the AI service right now. Please try again in a moment.", 503)
    with language.use(_shown_in(found["language"])):
        return JsonResponse({"found": found, "result": _result(found, workspace)})


@login_required
@require_POST
def message_plan(request):
    """The person corrected a detail, so only the calculation runs again."""
    workspace, body = get_user_workspace(request.user), _json(request)
    try:
        percent = float(body.get("percent") or 0)
    except (TypeError, ValueError):
        percent = 0
    found = {
        "event": body.get("event") if body.get("event") in supplier_message.EVENTS else "other",
        "supplier_id": _whole(body.get("supplier_id"), 1, 2**53),
        "days": _whole(body.get("days"), 1, supplier_message.MAX_DAYS),
        "percent": percent if -90 <= percent <= 500 else 0,
        "skus": [str(s) for s in body.get("skus") or []][:150] if isinstance(body.get("skus"), list) else [],
    }
    with language.use(_shown_in(body.get("language"))):
        return JsonResponse({"result": _result(found, workspace)})


def _order_details(request):
    workspace, body = get_user_workspace(request.user), _json(request)
    product = get_object_or_404(Product.objects.filter(workspace=workspace), pk=_whole(body.get("product_id"), 1, 2**53))
    supplier = get_object_or_404(Supplier.objects.filter(workspace=workspace), pk=_whole(body.get("supplier_id"), 1, 2**53))
    return body, product, supplier, _whole(body.get("quantity"), 1, 1_000_000), _whole(body.get("days"), 0, 500)


@login_required
@require_POST
def message_order(request):
    """Save a draft purchase order. A manager still has to approve it."""
    body, product, supplier, quantity, days = _order_details(request)
    if quantity is None or days is None:
        return _problem("Check the quantity and try again.")
    order = create_purchase_order(
        product=product, supplier=supplier, ordered_quantity=quantity, created_by=request.user,
        expected_delivery_date=timezone.localdate() + timedelta(days=days),
        notes=("Made from a supplier message. " + str(body.get("quote") or "")[:200]).strip(),
    )
    return JsonResponse({"number": order.po_number, "url": reverse("procurement:detail", args=[order.pk])})


@login_required
@require_POST
def message_write(request):
    body, product, supplier, quantity, days = _order_details(request)
    kind, wanted = body.get("kind"), body.get("language")
    if kind not in supplier_message.KINDS or wanted not in supplier_message.LANGUAGES or quantity is None or days is None:
        return _problem("Check the details and try again.")
    text, by_ai = supplier_message.write_reply(kind, wanted, supplier, product, quantity, days)
    digits = "".join(ch for ch in supplier.phone if ch.isdigit())
    return JsonResponse({
        "text": text, "by_ai": by_ai, "email": supplier.email,
        # Sample suppliers have made-up numbers, so the person picks the chat instead.
        "phone": digits if 10 <= len(digits) <= 15 and not supplier.is_demo else "",
    })
