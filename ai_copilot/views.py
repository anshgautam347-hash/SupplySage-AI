import json

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_POST

from ai_copilot.orchestrator import answer
from ai_copilot.resolver import AmbiguousProductError, ProductNotFoundError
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

    try:
        result = answer(question, workspace=workspace)
    except (ProductNotFoundError, AmbiguousProductError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except RuntimeError as exc:
        return JsonResponse({"error": str(exc)}, status=503)

    return JsonResponse(json.loads(json.dumps(result, default=str)))
