import logging

from django.conf import settings
from google import genai
from google.genai import types
from google.genai.errors import APIError

logger = logging.getLogger(__name__)

# Used automatically if the configured model is retired, missing, or busy.
FALLBACK_MODELS = ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash"]


def ask_gemini(prompt):
    """The only function that calls Gemini. Returns the model's raw JSON text reply."""
    if not settings.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not set in .env")

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    configured = getattr(settings, "GEMINI_MODEL", "") or ""
    models = ([configured] if configured else []) + [
        m for m in FALLBACK_MODELS if m != configured
    ]

    last_error = None
    for model in models:
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config={"response_mime_type": "application/json"},
            )
            if not getattr(response, "text", None):
                raise RuntimeError("Gemini returned an empty response.")
            return response.text
        except APIError as exc:
            # 404 = model retired, 429 = too many requests, 503 = busy: try next model.
            if exc.code in (404, 429, 503):
                logger.warning("Gemini model '%s' unavailable (HTTP %s): %s", model, exc.code, exc.message)
                last_error = exc
                continue
            raise RuntimeError(f"Gemini API request failed: {exc.message}") from exc
        except Exception as exc:
            last_error = exc
            raise RuntimeError("Gemini service is temporarily unavailable.") from exc

    raise RuntimeError(
        "No Gemini model is available right now. Please try again later."
    ) from last_error


def ask_gemini_media(prompt: str, data: bytes, mime_type: str) -> str:
    """Send a prompt and binary media (e.g. PNG/JPEG image) to Gemini and return raw JSON text."""
    if not settings.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not set.")

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    configured = getattr(settings, "GEMINI_MODEL", "") or ""
    models = ([configured] if configured else []) + [
        m for m in FALLBACK_MODELS if m != configured
    ]
    media_part = types.Part.from_bytes(data=data, mime_type=mime_type)

    last_error = None
    for model in models:
        try:
            response = client.models.generate_content(
                model=model,
                contents=[prompt, media_part],
                config={"response_mime_type": "application/json"},
            )
            if not getattr(response, "text", None):
                raise RuntimeError("Gemini returned an empty response.")
            return response.text
        except APIError as exc:
            if exc.code in (404, 429, 503):
                logger.warning("Gemini model '%s' unavailable (HTTP %s): %s", model, exc.code, exc.message)
                last_error = exc
                continue
            raise RuntimeError(f"Gemini API request failed: {exc.message}") from exc
        except Exception as exc:
            last_error = exc
            raise RuntimeError("Gemini service is temporarily unavailable.") from exc

    raise RuntimeError(
        "No Gemini model is available right now. Please try again later."
    ) from last_error
