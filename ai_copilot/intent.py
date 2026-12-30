"""Strict intent validation for Gemini AI Copilot structured JSON output."""

ALLOWED_INTENTS = {
    "simulate",
    "explain_risk",
    "high_risk_summary",
    "compare_strategies",
    "financial_exposure",
    "replenishment_recommendations",
    "supplier_performance",
    "delayed_shipments",
    "excess_inventory",
    "stock_status",
    "rescue_plan",
}

PRODUCT_REQUIRED_INTENTS = {"simulate", "explain_risk", "compare_strategies"}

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
    """Validate parsed JSON from Gemini. Raise ValueError for any invalid field or intent."""
    if not isinstance(data, dict):
        raise ValueError("The model reply must be a JSON object.")

    intent = data.get("intent")
    if intent == "unsupported":
        raise ValueError(
            "I can only assist with supply-chain questions (inventory risk, forecasting, "
            "simulations, strategy comparison, suppliers, procurement, or shipments)."
        )
    if intent not in ALLOWED_INTENTS:
        raise ValueError(f"Unsupported intent: {intent}")

    clean = {"intent": intent}

    product = str(data.get("product") or "").strip()
    if intent in PRODUCT_REQUIRED_INTENTS:
        if not product:
            raise ValueError("No product was named in the question.")
        clean["product"] = product
    elif product:
        clean["product"] = product

    if intent in ("simulate", "compare_strategies", "financial_exposure"):
        for key, (low, high) in LIMITS.items():
            value = data.get(key)
            if value is None:
                value = DEFAULTS[key]
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise ValueError(f"{key} must be a number.")
            if not low <= value <= high:
                raise ValueError(f"{key} must be between {low} and {high}.")
            clean[key] = value

    return clean
