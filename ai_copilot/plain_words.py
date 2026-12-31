"""Turn calculated results into short, plain sentences, in the language being used."""
import math

from ai_copilot.language import tr


def money(value):
    return f"${float(value):,.2f}"


def count(number, singular, plural=None):
    return f"{number:,} {tr(singular if number == 1 else (plural or singular + 's'))}"


def days(value):
    if value is None:
        return tr("an unknown time")
    if value < 1:
        return tr("less than a day")
    shown = f"{value:.0f}" if value >= 10 else f"{value:g}"
    return tr("about 1 day") if shown == "1" else tr("about {n} days", n=shown)


def _case(demand_pct, delay_days):
    change = f"demand {'rises' if demand_pct > 0 else 'falls'} {{pct}}%" if demand_pct else ""
    late = "the supplier is {late} late" if delay_days else ""
    if not change and not late:
        return tr("If nothing unusual happens")
    return tr("If " + " and ".join(filter(None, (change, late))),
              pct=f"{abs(demand_pct):g}", late=count(int(delay_days), "day"))


def simulation_sentence(name, demand_pct, delay_days, horizon, result):
    percent = round(result.stockout_probability * 100)
    if percent >= 95:
        template = "{case}, {name} is almost certain to run out in the next {time}."
    elif percent >= 60:
        template = "{case}, {name} is likely to run out in the next {time}."
    elif percent >= 25:
        template = "{case}, {name} is at some risk of running out in the next {time}."
    else:
        template = "{case}, {name} is unlikely to run out in the next {time}."
    text = tr(template, case=_case(demand_pct, delay_days), name=name, time=count(int(horizon), "day"))
    short = math.ceil(result.average_unmet_demand)
    if short > 0:
        cost = result.estimated_financial_exposure["average_unmet_demand_cost"]
        text += " " + tr("You would be short about {short}, worth {cost}.", short=count(short, "unit"), cost=money(cost))
    return text


def risk_count_sentence(assessments):
    high = sum(1 for a in assessments if a.risk_level == "High")
    medium = sum(1 for a in assessments if a.risk_level == "Medium")
    verb = {True: "is", False: "are"}
    return tr("Out of {products}, {high} at high risk and {medium} at medium risk of running out.",
              products=count(len(assessments), "product"), n=len(assessments), high_n=high, medium_n=medium,
              high=f"{high} {verb[high == 1]}", medium=f"{medium} {verb[medium == 1]}")


def money_sentence(product, impact):
    total = money(impact.total_inventory_value)
    if product is None:
        return tr("Your stock is worth {total}. {risk} of it is in products at risk of running out.",
                  total=total, risk=money(impact.inventory_value_at_risk))
    if impact.inventory_value_at_risk:
        return tr("Your {name} stock is worth {total}. {name} is at risk of running out.", name=product.name, total=total)
    return tr("Your {name} stock is worth {total}. {name} is not at risk of running out.", name=product.name, total=total)


def risk_reasons(product, risk):
    lead, left = int(product.supplier_lead_time_days), risk.days_of_inventory_remaining
    level, need = f"{product.reorder_level:,}", f"{round(risk.lead_time_demand):,}"
    reasons = []
    if product.available_stock <= 0:
        reasons.append(tr("There is no stock available to sell."))
    elif left is not None:
        reasons.append(tr("Stock lasts {left}, less than the {lead} a delivery takes." if left < lead
                          else "Stock lasts {left}, more than the {lead} a delivery takes.",
                          left=days(left), lead=count(lead, "day")))
    if product.current_stock <= product.reorder_level:
        reasons.append(tr("Stock ({stock}) is at or below your reorder level ({level}).",
                          stock=f"{product.current_stock:,}", level=level))
    if risk.lead_time_demand > product.reorder_level:
        reasons.append(tr("You need about {need} units while waiting for a delivery, but your reorder level is only {level}.",
                          need=need, level=level))
    if risk.demand_cv >= 0.30:
        reasons.append(tr("Daily sales go up and down a lot, so they are hard to predict."))
    score = float(product.supplier.reliability_score)
    if score < 80:
        reasons.append(tr("{supplier} has a low reliability score ({score}%).", supplier=product.supplier.name, score=f"{score:g}"))
    return reasons


def risk_advice(product, risk):
    advice = []
    if risk.risk_level == "High":
        advice.append(tr("Order now from {supplier}.", supplier=product.supplier.name))
        advice.append(tr('Ask me "What should I do about {name}?" for a full rescue plan.', name=product.name))
    elif risk.risk_level == "Medium":
        advice.append(tr("Check daily sales closely and plan the next order soon."))
    elif risk.is_excess_stock:
        advice.append(tr("Pause new orders until stock comes down."))
    else:
        advice.append(tr("No action needed right now."))
    if risk.risk_level != "Low" and risk.lead_time_demand > product.reorder_level:
        advice.append(tr("Raise the reorder level from {level} to about {need}.",
                         level=f"{product.reorder_level:,}", need=f"{round(risk.lead_time_demand):,}"))
    return advice


def strategy_sentence(name, traditional, supplysage):
    old, new = traditional.average_unmet_demand, supplysage.average_unmet_demand
    values = {"name": name, "old": f"{math.ceil(old):,}", "new": f"{math.ceil(new):,}",
              "old_units": count(math.ceil(old), "unit"), "new_units": count(math.ceil(new), "unit")}
    if old - new >= 1:
        return tr("SupplySage ordering cuts the {name} shortage from about {old} to {new_units}.", **values)
    if new - old >= 1:
        return tr("Here, traditional ordering does better for {name}: about {old} units short, against {new} with SupplySage.", **values)
    if old >= 1:
        return tr("Both ways leave {name} about {old_units} short, because the next delivery is too far away. "
                  "Ask me for a rescue plan for {name} instead.", **values)
    return tr("Both ways keep {name} in stock for this period.", **values)
