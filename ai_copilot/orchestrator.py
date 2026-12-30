"""
Gemini AI Copilot orchestrator.

Gemini parses natural-language questions into validated structured JSON intents.
All calculations are executed strictly by SupplySage Python backend services.
"""
import json
from dataclasses import asdict

from ai_copilot.gemini_client import ask_gemini
from ai_copilot.intent import validate_intent
from ai_copilot.rescue_plan import build_rescue_plan
from ai_copilot.resolver import resolve_product
from inventory.models import Product
from inventory.optimization import calculate_inventory_optimization
from logistics.models import Shipment
from logistics.services import analyze_shipment_delay_impact
from procurement.services import build_replenishment_plan
from risk_management.financial import analyze_financial_impact
from risk_management.services import assess_all_products, assess_product_risk
from simulation.monte_carlo import MonteCarloInput, run_monte_carlo_simulation
from simulation.services import SimulationInput, run_product_simulation
from simulation.strategy import compare_inventory_strategies
from suppliers.services import get_all_supplier_performance

PROMPT = """You convert a supply chain question into strict JSON only (no markdown fences).
Allowed intents:
- "stock_status": current stock, days of cover, or run-out timing for one named product; OR, if no product is named, a list of products that are short or at their reorder level
- "rescue_plan": what to DO about a stockout: how to avoid it, survive it, or cover the gap until delivery (product optional; leave it out to use the most urgent product)
- "explain_risk": explain risk for one named product
- "high_risk_summary": list products with highest stockout risk or needing immediate attention
- "simulate": simulate demand change / supplier delay for one named product
- "compare_strategies": compare traditional vs SupplySage inventory strategy for one named product
- "financial_exposure": explain financial exposure (optionally for one named product and scenario)
- "replenishment_recommendations": which products should be reordered today, suggested quantities and their suppliers
- "supplier_performance": which suppliers have the best or worst delivery performance
- "delayed_shipments": which shipments are delayed or may cause stockouts
- "excess_inventory": which products have excess inventory
- "unsupported": only for questions clearly unrelated to stock, products, suppliers, orders, deliveries, costs or demand. If unsure, choose the closest intent above

Examples:
- "When will Sensor run out?" -> stock_status with product "Sensor"
- "What is short right now?" -> stock_status with no product
- "What should I do about Sensor?" -> rescue_plan with product "Sensor"
- "Give me a rescue plan" -> rescue_plan with no product
- "What should we order and from whom?" -> replenishment_recommendations

Keys:
"intent": one of the allowed intents above
"product": product name or SKU (required for explain_risk, simulate, compare_strategies; optional for stock_status, rescue_plan and financial_exposure)
"demand_increase_pct": number from -80 to 500 (optional; default 0)
"supplier_delay_days": integer from 0 to 180 (optional; default 0)
"duration_days": integer from 1 to 180 (optional; default 30)

Question: {question}
"""


def _strip_fences(text):
    """Remove markdown code fences that the model sometimes adds around its JSON."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:]
    return text.strip()


def _stock_facts(product):
    """Stock numbers for one product, read live from the database fields."""
    stock = int(product.current_stock or 0)
    reorder = int(product.reorder_level or 0)
    # Same demand estimate as the reorder and rescue plans, so all answers agree.
    opt = calculate_inventory_optimization(product)
    demand = opt.effective_daily_demand
    lead = int(product.supplier_lead_time_days or 0)
    days = opt.days_of_inventory_remaining
    return {
        "product_id": product.id,
        "sku": product.sku,
        "product_name": product.name,
        "current_stock": stock,
        "reorder_level": reorder,
        "expected_daily_demand": round(demand, 2),
        "days_of_cover": days,
        "supplier_name": product.supplier.name if product.supplier_id else None,
        "lead_time_days": lead,
        "below_reorder_level": stock <= reorder,
        "will_run_out_before_restock": days is not None and days < lead,
    }


def _stock_sentence(f):
    name = f["product_name"]
    stock = f["current_stock"]
    if stock <= 0:
        return f"{name} is out of stock. Order now."
    if f["days_of_cover"] is None:
        return f"{name} has {stock} units. No daily demand is recorded, so run-out time cannot be estimated."
    if f["will_run_out_before_restock"]:
        return (f"{name} has {stock} units, about {f['days_of_cover']} days of cover. "
                f"That is less than its {f['lead_time_days']}-day supplier lead time, so order now.")
    if f["below_reorder_level"]:
        return f"{name} has {stock} units, at or below its reorder level of {f['reorder_level']}. Reorder soon."
    return f"{name} has {stock} units, about {f['days_of_cover']} days of cover. Stock is healthy."


def answer(question, workspace=None):
    """Full pipeline: ask Gemini -> validate JSON -> resolve product -> run backend service."""
    raw = ask_gemini(PROMPT.format(question=question))
    try:
        parsed = json.loads(_strip_fences(raw))
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("AI model returned malformed JSON. Please rephrase your question.") from exc

    intent = validate_intent(parsed)
    intent_name = intent["intent"]

    if intent_name == "rescue_plan":
        product = resolve_product(intent["product"], workspace=workspace) if intent.get("product") else None
        return build_rescue_plan(product=product, workspace=workspace)

    if intent_name == "stock_status":
        if intent.get("product"):
            product = resolve_product(intent["product"], workspace=workspace)
            facts = _stock_facts(product)
            return {
                "type": "stock_status",
                "scope": f"{product.name} ({product.sku})",
                **facts,
                "explanation": _stock_sentence(facts),
                "calculation_source": "SupplySage live inventory data (current stock, expected daily demand, lead time)",
            }

        products = Product.objects.select_related("supplier")
        if workspace is not None:
            products = products.filter(workspace=workspace)
        rows = [_stock_facts(p) for p in products]
        shortages = [r for r in rows if r["will_run_out_before_restock"] or r["below_reorder_level"]]
        shortages.sort(key=lambda r: (r["days_of_cover"] is None, r["days_of_cover"] or 0))
        if not rows:
            explanation = "There are no products in your workspace yet."
        elif not shortages:
            explanation = f"None of your {len(rows)} product(s) are short or at their reorder level."
        else:
            explanation = (f"{len(shortages)} of your {len(rows)} product(s) will run out before a new order "
                           "arrives or are at their reorder level.")
        return {
            "type": "shortage_check",
            "total_products": len(rows),
            "shortage_count": len(shortages),
            "products": shortages[:8],
            "explanation": explanation,
            "calculation_source": "SupplySage live inventory data (days of cover vs supplier lead time)",
        }

    if intent_name == "replenishment_recommendations":
        plan = [r for r in build_replenishment_plan(workspace=workspace) if r.needs_replenishment][:8]
        return {
            "type": "replenishment_recommendations",
            "count": len(plan),
            "items": [
                {
                    "sku": r.product.sku,
                    "product_name": r.product.name,
                    "supplier_name": r.product.supplier.name if r.product.supplier_id else None,
                    "lead_time_days": int(r.product.supplier_lead_time_days or 0),
                    "available_stock": r.available_stock,
                    "dynamic_reorder_point": r.dynamic_reorder_point,
                    "recommended_order_quantity": r.recommended_order_quantity,
                    "estimated_cost": round(r.recommended_order_quantity * float(r.product.unit_price), 2),
                }
                for r in plan
            ],
            "explanation": f"Found {len(plan)} product(s) at or below their dynamic reorder point requiring replenishment review.",
            "calculation_source": "SupplySage Python Replenishment Planner (build_replenishment_plan)",
        }

    if intent_name == "supplier_performance":
        metrics = get_all_supplier_performance(workspace=workspace)
        return {
            "type": "supplier_performance",
            "suppliers": [
                {
                    "supplier_name": m.supplier.name,
                    "has_history": m.has_historical_deliveries,
                    "on_time_rate": m.on_time_delivery_rate,
                    "fulfillment_rate": m.fulfillment_rate,
                    "average_delay_days": m.average_delivery_delay,
                    "configured_reliability": float(m.supplier.reliability_score),
                    "label": m.performance_label,
                }
                for m in metrics[:8]
            ],
            "explanation": "Ranked suppliers strictly using measured delivery records where available (configured scores shown separately).",
            "calculation_source": "SupplySage Python Supplier Performance Engine",
        }

    if intent_name == "delayed_shipments":
        qs = Shipment.objects.select_related("supplier", "purchase_order", "purchase_order__product").filter(
            status=Shipment.STATUS_DELAYED
        )
        if workspace is not None:
            qs = qs.filter(workspace=workspace)
        delayed = list(qs[:8])
        impacts = [analyze_shipment_delay_impact(s) for s in delayed]
        return {
            "type": "delayed_shipments",
            "count": len(impacts),
            "shipments": [
                {
                    "reference": i.shipment.reference,
                    "product_sku": i.product_sku,
                    "delay_days": i.shipment.delay_days,
                    "estimated_shortage_units": i.estimated_shortage_units,
                    "causes_stockout_risk": i.causes_stockout_risk,
                    "recommended_action": i.recommended_action,
                }
                for i in impacts
            ],
            "explanation": f"Found {len(impacts)} delayed shipment(s) currently tracked.",
            "calculation_source": "SupplySage Python Logistics Delay Impact Engine",
        }

    if intent_name == "excess_inventory":
        assessments = [a for a in assess_all_products(workspace=workspace) if a.is_excess_stock][:8]
        return {
            "type": "excess_inventory",
            "count": len(assessments),
            "products": [
                {
                    "product_id": a.product.id,
                    "sku": a.product.sku,
                    "product_name": a.product.name,
                    "current_stock": a.product.current_stock,
                    "days_of_inventory_remaining": a.days_of_inventory_remaining,
                }
                for a in assessments
            ],
            "explanation": f"Identified {len(assessments)} product(s) with over 90 days of inventory cover.",
            "calculation_source": "SupplySage Python Risk Engine (excess stock detection)",
        }

    if intent_name == "high_risk_summary":
        assessments = assess_all_products(workspace=workspace)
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
        product = resolve_product(intent["product"], workspace=workspace) if intent.get("product") else None
        impact = analyze_financial_impact(
            product=product,
            workspace=workspace,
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

    product = resolve_product(intent["product"], workspace=workspace)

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
