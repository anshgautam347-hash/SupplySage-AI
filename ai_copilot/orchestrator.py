"""
Gemini AI Copilot orchestrator.

Gemini parses natural-language questions into validated structured JSON intents.
All calculations are executed strictly by SupplySage Python backend services.
"""
import json
from dataclasses import asdict

from ai_copilot.gemini_client import ask_gemini
from ai_copilot.intent import validate_intent
from ai_copilot.resolver import resolve_product
from risk_management.financial import analyze_financial_impact
from risk_management.services import assess_all_products, assess_product_risk
from simulation.monte_carlo import MonteCarloInput, run_monte_carlo_simulation
from simulation.services import SimulationInput, run_product_simulation
from simulation.strategy import compare_inventory_strategies

PROMPT = """You convert a supply chain question into strict JSON only (no markdown fences).
Allowed intents:
- "explain_risk": explain risk for one named product
- "high_risk_summary": list products with highest stockout risk or needing immediate attention
- "simulate": simulate demand change / supplier delay for one named product
- "compare_strategies": compare traditional vs SupplySage inventory strategy for one named product
- "financial_exposure": explain financial exposure (optionally for one named product and scenario)

Keys:
"intent": one of the allowed intents above
"product": product name or SKU (required for explain_risk, simulate, compare_strategies; optional for financial_exposure)
"demand_increase_pct": number from -80 to 500 (optional; default 0)
"supplier_delay_days": integer from 0 to 180 (optional; default 0)
"duration_days": integer from 1 to 180 (optional; default 30)

Question: {question}
"""


def answer(question):
    """Full pipeline: ask Gemini -> validate JSON -> resolve product -> run backend service."""
    raw = ask_gemini(PROMPT.format(question=question))
    try:
        parsed = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("AI model returned malformed JSON. Please rephrase your question.") from exc

    intent = validate_intent(parsed)
    intent_name = intent["intent"]

    if intent_name == "high_risk_summary":
        assessments = assess_all_products()
        top_items = [a for a in assessments if a.risk_level in ("High", "Medium")][:5]
        return {
            "type": "high_risk_summary",
            "total_products": len(assessments),
            "high_risk_count": sum(1 for a in assessments if a.risk_level == "High"),
            "medium_risk_count": sum(1 for a in assessments if a.risk_level == "Medium"),
            "products": [
                {
                    "product_id": a.product.id,
                    "sku": a.product.sku,
                    "product_name": a.product.name,
                    "risk_level": a.risk_level,
                    "current_stock": a.product.current_stock,
                    "reorder_level": a.product.reorder_level,
                    "days_of_inventory_remaining": a.days_of_inventory_remaining,
                    "supplier_lead_time_days": a.product.supplier_lead_time_days,
                    "contributing_factors": a.contributing_factors,
                }
                for a in top_items
            ],
            "explanation": (
                f"Identified {sum(1 for a in assessments if a.risk_level == 'High')} high-risk "
                f"and {sum(1 for a in assessments if a.risk_level == 'Medium')} medium-risk "
                f"SKU(s) out of {len(assessments)} assessed products using heuristic rules."
            ),
            "calculation_source": "SupplySage Python Risk Engine (assess_all_products)",
        }

    if intent_name == "financial_exposure":
        product = resolve_product(intent["product"]) if intent.get("product") else None
        impact = analyze_financial_impact(
            product=product,
            demand_increase_pct=intent["demand_increase_pct"],
            supplier_delay_days=int(intent["supplier_delay_days"]),
            duration_days=int(intent["duration_days"]),
            iterations=250,
            random_seed=42,
        )
        return {
            "type": "financial_exposure",
            "scope": f"{product.name} ({product.sku})" if product else "Entire Portfolio",
            "product": product.sku if product else None,
            "product_id": product.id if product else None,
            "total_inventory_value": impact.total_inventory_value,
            "inventory_value_at_risk": impact.inventory_value_at_risk,
            "excess_inventory_value": impact.excess_inventory_value,
            "estimated_holding_cost_per_30d": impact.estimated_holding_cost_per_30d,
            "scenario_summaries": impact.scenario_summaries,
            "explanation": (
                f"Recorded acquisition value is ${impact.total_inventory_value:,.2f}, with "
                f"${impact.inventory_value_at_risk:,.2f} tied to High/Medium risk SKUs and "
                f"${impact.excess_inventory_value:,.2f} estimated excess stock. "
                "Scenario exposure figures are simulated at unit acquisition cost (not lost revenue)."
            ),
            "calculation_source": "SupplySage Python Financial Analytics (analyze_financial_impact)",
        }

    product = resolve_product(intent["product"])

    if intent_name == "simulate":
        sim_input = SimulationInput(
            demand_increase_pct=intent["demand_increase_pct"],
            supplier_delay_days=int(intent["supplier_delay_days"]),
            duration_days=int(intent["duration_days"]),
        )
        comparison = run_product_simulation(product, sim_input)
        mc_result = run_monte_carlo_simulation(
            product,
            MonteCarloInput(
                demand_increase_pct=intent["demand_increase_pct"],
                supplier_delay_days=int(intent["supplier_delay_days"]),
                duration_days=int(intent["duration_days"]),
                iterations=250,
                random_seed=42,
            ),
        )
        return {
            "type": "simulation",
            "product": product.sku,
            "product_id": product.id,
            "product_name": product.name,
            "comparison": comparison,
            "monte_carlo_summary": {
                "stockout_probability": mc_result.stockout_probability,
                "service_level": mc_result.service_level,
                "average_unmet_demand": mc_result.average_unmet_demand,
                "average_remaining_inventory": mc_result.average_remaining_inventory,
                "average_unmet_demand_cost": mc_result.estimated_financial_exposure[
                    "average_unmet_demand_cost"
                ],
                "uses_fallback_assumptions": mc_result.uses_fallback_assumptions,
            },
            "explanation": (
                f"Under a {intent['demand_increase_pct']:+.0f}% demand shift and "
                f"+{int(intent['supplier_delay_days'])}d supplier delay over "
                f"{int(intent['duration_days'])} days, estimated stockout probability is "
                f"{mc_result.stockout_frequency_rate:.1f}% with avg unmet demand of "
                f"{mc_result.average_unmet_demand:.1f} units."
            ),
            "calculation_source": "SupplySage Python Deterministic & Monte Carlo Engines",
        }

    if intent_name == "compare_strategies":
        mc_input = MonteCarloInput(
            demand_increase_pct=intent["demand_increase_pct"],
            supplier_delay_days=int(intent["supplier_delay_days"]),
            duration_days=int(intent["duration_days"]),
            iterations=250,
            random_seed=42,
        )
        strat = compare_inventory_strategies(product, mc_input)
        return {
            "type": "strategy_comparison",
            "product": product.sku,
            "product_id": product.id,
            "product_name": product.name,
            "traditional": asdict(strat.traditional),
            "supplysage": asdict(strat.supplysage),
            "comparison_deltas": strat.comparison_deltas,
            "explanation": strat.comparison_deltas["summary"],
            "trade_offs": strat.explanation["trade_offs"],
            "calculation_source": "SupplySage Python Strategy Benchmarking (common random numbers)",
        }

    risk = assess_product_risk(product)
    return {
        "type": "risk",
        "product": product.sku,
        "product_id": product.id,
        "product_name": product.name,
        "risk_level": risk.risk_level,
        "days_of_inventory_remaining": risk.days_of_inventory_remaining,
        "supplier_lead_time_days": product.supplier_lead_time_days,
        "contributing_factors": risk.contributing_factors,
        "explanation": risk.explanation,
        "actions": risk.suggested_actions,
        "calculation_source": "SupplySage Python Risk Engine (assess_product_risk)",
    }
