ALLOWED_INTENTS = {"simulate", "explain_risk"}

LIMITS = {
    "demand_increase_pct": (-80.0, 500.0),
    "supplier_delay_days": (0.0, 180.0),
    "duration_days": (1.0, 180.0),
}

DEFAULTS = {
    "demand_increase_pct": 0.0,
    "supplier_delay_days": 0.0,
    "duration_days": 30.0,
}


def validate_intent(data):
    """Check the parsed JSON from the model. Raise ValueError if anything is wrong."""
    if not isinstance(data, dict):
        raise ValueError("The model reply must be a JSON object.")

    intent = data.get("intent")
    if intent not in ALLOWED_INTENTS:
        raise ValueError(f"Unsupported intent: {intent}")

    product = str(data.get("product") or "").strip()
    if not product:
        raise ValueError("No product was named in the question.")

    clean = {"intent": intent, "product": product}

    if intent == "simulate":
        for key, (low, high) in LIMITS.items():
            value = data.get(key)
            if value is None:
                value = DEFAULTS[key]  # not mentioned in the question, so use the app default
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise ValueError(f"{key} must be a number.")
            if not low <= value <= high:
                raise ValueError(f"{key} must be between {low} and {high}.")
            clean[key] = value

    return clean
