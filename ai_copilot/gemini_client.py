import logging
import time
from functools import lru_cache

from django.conf import settings
from google import genai
from google.genai import types
from google.genai.errors import APIError

try:  # newer versions of google-genai use httpx2, older ones httpx
    from httpx2 import Limits
except ImportError:
    from httpx import Limits

logger = logging.getLogger(__name__)

# Used automatically if the configured model is retired, missing, or busy.
FALLBACK_MODELS = ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash"]

REST_SECONDS = 60
_resting = {}  # model -> time until which it is tried last, because it was just unavailable
_no_minimal = set()  # models that do not accept the fastest thinking setting


@lru_cache(maxsize=1)
def _client(api_key):
    """One shared client. Keeping the connection open saves a new handshake on every question."""
    limits = Limits(max_keepalive_connections=5, keepalive_expiry=240)
    return genai.Client(api_key=api_key, http_options={"client_args": {"limits": limits}, "timeout": 25000})


def _config(model):
    # Turning a question into a few JSON fields needs no long reasoning, so ask for the quickest reply.
    thinking = None if model in _no_minimal else types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL)
    return types.GenerateContentConfig(response_mime_type="application/json", thinking_config=thinking)


def _generate(client, model, contents):
    try:
        return client.models.generate_content(model=model, contents=contents, config=_config(model))
    except APIError as exc:
        if exc.code != 400 or model in _no_minimal:
            raise
        # The model may not know this setting: try once without it, and remember if that was the reason.
        _no_minimal.add(model)
        try:
            return client.models.generate_content(model=model, contents=contents, config=_config(model))
        except Exception:
            _no_minimal.discard(model)
            raise


def ask_gemini(prompt, audio=None, image=None):
    """
    The only function that calls Gemini. Returns the model's raw JSON text reply.
    audio is an optional WAV recording of the question, image an optional (bytes, mime type) photo.
    """
    if not settings.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not set in .env")

    client = _client(settings.GEMINI_API_KEY)
    contents = prompt
    if audio:
        contents = [prompt, types.Part.from_bytes(data=audio, mime_type="audio/wav")]
    elif image:
        contents = [prompt, types.Part.from_bytes(data=image[0], mime_type=image[1])]
    configured = getattr(settings, "GEMINI_MODEL", "") or ""
    models = ([configured] if configured else []) + [
        m for m in FALLBACK_MODELS if m != configured
    ]
    models.sort(key=lambda m: _resting.get(m, 0) > time.monotonic())  # recently unavailable models go last

    last_error = None
    for model in models:
        try:
            response = _generate(client, model, contents)
            if not getattr(response, "text", None):
                raise RuntimeError("Gemini returned an empty response.")
            return response.text
        except APIError as exc:
            # 404 = model retired, 429 = too many requests, 503 = busy: try next model.
            if exc.code in (404, 429, 503):
                logger.warning("Gemini model '%s' unavailable (HTTP %s): %s", model, exc.code, exc.message)
                _resting[model] = time.monotonic() + REST_SECONDS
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
