import json

from ai_copilot.gemini_client import ask_gemini
from ai_copilot.intent import validate_intent
from ai_copilot.resolver import resolve_product
from risk_management.services import assess_product_risk
from simulation.services import SimulationInput, run_product_simulation


PROMPT = """You convert a supply chain question into JSON. Reply with JSON only, using these keys:
"intent": "simulate" or "explain_risk"
"product": the product name or SKU mentioned
"demand_increase_pct": number from -80 to 500 (only for simulate)
"supplier_delay_days": integer from 0 to 180 (only for simulate)
"duration_days": integer from 1 to 180 (only for simulate)

Question: {question}
"""


def answer(question):
    """Full pipeline: ask Gemini, validate, resolve the product, run the existing service."""
    raw = ask_gemini(PROMPT.format(question=question))
    intent = validate_intent(json.loads(raw))
    product = resolve_product(intent["product"])

    if intent["intent"] == "simulate":
        sim_input = SimulationInput(
            demand_increase_pct=intent["demand_increase_pct"],
            supplier_delay_days=int(intent["supplier_delay_days"]),
            duration_days=int(intent["duration_days"]),
        )
        comparison = run_product_simulation(product, sim_input)
        return {"type": "simulation", "product": product.sku, "comparison": comparison}

    risk = assess_product_risk(product)
    return {
        "type": "risk",
        "product": product.sku,
        "risk_level": risk.risk_level,
        "explanation": risk.explanation,
        "actions": risk.suggested_actions,
    }
