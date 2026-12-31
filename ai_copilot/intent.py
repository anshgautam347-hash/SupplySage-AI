"""Strict intent validation for Gemini AI Copilot structured JSON output."""
from ai_copilot.facts import FACTS, RANKED_BY
from ai_copilot.language import tr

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
    "quick_fact",
    "find_best",
    "how_calculated",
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
            tr("I'm best at questions about your stock, suppliers, orders and deliveries. Try one of these:")
        )
    if intent not in ALLOWED_INTENTS:
        raise ValueError(f"Unsupported intent: {intent}")

    clean = {"intent": intent}

    product = str(data.get("product") or "").strip()
    if intent in PRODUCT_REQUIRED_INTENTS:
        if not product:
            raise ValueError(tr("Which product do you mean? Say its name or code, for example Sensor."))
        clean["product"] = product
    elif product:
        clean["product"] = product

    if intent == "quick_fact":
        facts = data.get("facts")
        clean["facts"] = [f for f in facts if f in FACTS] if isinstance(facts, list) else []
        clean["supplier"] = str(data.get("supplier") or "").strip()
        clean["explain"] = data.get("explain") is True
        clean["claimed"] = data["claimed"] if type(data.get("claimed")) is int else None
        if not clean["facts"]:
            if not product:
                raise ValueError(tr("Sorry, I didn't catch that. Could you say it another way?"))
            clean["intent"] = "stock_status"
    if intent == "find_best":
        clean["by"], clean["order"] = data.get("by"), data.get("order")
        if (clean["by"], clean["order"]) not in RANKED_BY:
            raise ValueError(tr("Sorry, I didn't catch that. Could you say it another way?"))
    if intent == "how_calculated":
        clean["topic"] = str(data.get("topic") or "")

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
