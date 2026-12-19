from django.conf import settings
from google import genai
from google.genai.errors import APIError

# Used automatically if the main model is retired, missing, or busy.
FALLBACK_MODELS = ["gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-3.8-flash"]


def ask_gemini(prompt):
    """The only function that calls Gemini. Returns the model's raw text reply."""
    if not settings.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not set in .env")

    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    models = [settings.GEMINI_MODEL] + [m for m in FALLBACK_MODELS if m != settings.GEMINI_MODEL]

    last_error = None
    for model in models:
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt,
                config={"response_mime_type": "application/json"},
            )
            return response.text
        except APIError as exc:
            # 404 = model retired, 429 = too many requests, 503 = busy: try the next model.
            if exc.code in (404, 429, 503):
                last_error = exc
                continue
            raise

    raise RuntimeError("No Gemini model is available right now. Please try again later.") from last_error
