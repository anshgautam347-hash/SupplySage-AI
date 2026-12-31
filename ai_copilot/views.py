import json
import re

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

from ai_copilot import language
from ai_copilot.orchestrator import STARTERS, answer, listen
from ai_copilot.resolver import ProductNotFoundError
from inventory.models import Product
from workspaces.services import get_user_workspace


@login_required
def copilot_index(request):
    """Render the integrated AI Copilot chat interface scoped to user's workspace."""
    workspace = get_user_workspace(request.user)
    sample_products = list(
        Product.objects.filter(workspace=workspace).order_by("name").values_list("name", "sku")[:4]
    )
    suggestions = ["Which products have the highest stockout risk?"]
    if sample_products:
        first_name, first_sku = sample_products[0]
        suggestions.append(f"Explain the inventory risk for {first_name} ({first_sku})")
        suggestions.append(
            f"Simulate a 30% demand increase and 7 day supplier delay for {first_sku} over 30 days"
        )
        suggestions.append(
            f"Compare traditional and SupplySage strategies for {first_sku} with a 20% demand spike"
        )
    suggestions.append("Explain the financial exposure across our inventory")

    gemini_configured = bool(
        getattr(settings, "GEMINI_API_KEY", "") and getattr(settings, "GEMINI_MODEL", "")
    )
    return render(
        request,
        "ai_copilot/index.html",
        {
            "suggestions": suggestions,
            "gemini_configured": gemini_configured,
            "active_nav": "ai_copilot",
        },
    )


def _retry_questions(question, error):
    """The same question again, once for each product the person might have meant."""
    pattern = re.compile(re.escape(error.asked), re.IGNORECASE) if error.asked else None
    if pattern and pattern.search(question):
        return [pattern.sub(lambda _: product.name, question, count=1) for product in error.options]
    return [f"{question.rstrip('?. ')} for {product.name}" for product in error.options]


def _language_of(question, last_used):
    """Each message is answered in its own language. Short ones like "Sensor" keep the last language used."""
    return language.detect(question) or (language.MARATHI if last_used == language.MARATHI else language.ENGLISH)


@login_required
@require_POST
def ask(request):
    workspace = get_user_workspace(request.user)
    try:
        body = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Send JSON with a 'question' field."}, status=400)

    question = str(body.get("question", "")).strip()
    if not question:
        return JsonResponse({"error": "The question is empty."}, status=400)

    spoken = _language_of(question, body.get("lang"))
    with language.use(spoken):
        return _answer_json(question, workspace, spoken, last_product=str(body.get("product") or "")[:80])


MAX_RECORDING_BYTES = 1_000_000  # about 30 seconds


@login_required
@require_POST
def voice(request):
    """Answer a spoken question. The language is recognised from the speech itself."""
    if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_RECORDING_BYTES:
        return JsonResponse({"error": "That recording is too long."}, status=413)
    audio = request.body
    if audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
        return JsonResponse({"error": "Send a WAV recording."}, status=400)
    workspace = get_user_workspace(request.user)
    try:
        last_product = request.GET.get("product", "")[:80]
        heard, understood = listen(audio, workspace, last_product)
    except RuntimeError as exc:
        return JsonResponse({"error": str(exc)}, status=503)
    if not heard:
        return JsonResponse({"heard": ""})
    spoken = _language_of(heard, request.GET.get("lang"))
    with language.use(spoken):
        return _answer_json(heard, workspace, spoken, understood=understood, last_product=last_product, heard=heard)


def _answer_json(question, workspace, spoken, understood=None, last_product="", **extra):
    extra["lang"] = spoken
    try:
        result = answer(question, workspace=workspace, understood=understood, last_product=last_product)
    except ProductNotFoundError as exc:
        return JsonResponse({
            "error": str(exc),
            **extra,
            "suggestions": _retry_questions(question, exc),
            "labels": [f"{product.name} ({product.sku})" for product in exc.options],
        }, status=400)
    except ValueError as exc:
        return JsonResponse({
            "error": str(exc), **extra, "suggestions": [language.tr(q) for q in STARTERS],
        }, status=400)
    except RuntimeError as exc:
        return JsonResponse({"error": str(exc), **extra}, status=503)

    return JsonResponse(json.loads(json.dumps({**result, **extra}, default=str)))
