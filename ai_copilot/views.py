import json

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from ai_copilot.orchestrator import answer
from ai_copilot.resolver import AmbiguousProductError, ProductNotFoundError


@login_required
@require_POST
def ask(request):
    try:
        body = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Send JSON with a 'question' field."}, status=400)

    question = str(body.get("question", "")).strip()
    if not question:
        return JsonResponse({"error": "The question is empty."}, status=400)

    try:
        result = answer(question)
    except (ProductNotFoundError, AmbiguousProductError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    except RuntimeError as exc:
        return JsonResponse({"error": str(exc)}, status=503)

    # Dataclasses hold Product objects, so convert them to plain text for JSON.
    return JsonResponse(json.loads(json.dumps(result, default=str)))
