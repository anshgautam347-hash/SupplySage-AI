"""
Stockout rescue plan: what to do when an item runs out before its next delivery.

Every number comes from live workspace data. Nothing here calls Gemini, and
nothing is ordered automatically.
"""
import math

from django.utils import timezone

from inventory.models import Product
from inventory.optimization import calculate_inventory_optimization
from procurement.models import PurchaseOrder
from procurement.services import rank_suppliers_for_product

OPEN_PO_STATUSES = (
    PurchaseOrder.STATUS_APPROVED,
    PurchaseOrder.STATUS_SENT,
    PurchaseOrder.STATUS_PARTIALLY_RECEIVED,
)


def _simulate(stock, demand, horizon, arrivals):
    """Walk day by day. Returns (units of demand not served, days not fully served)."""
    unmet, short_days = 0.0, 0
    for day in range(horizon):
        stock += sum(qty for arrival_day, qty in arrivals if arrival_day == day)
        served = min(stock, demand)
        stock -= served
        if demand - served > 1e-6:
            unmet += demand - served
            short_days += 1
    return unmet, short_days


def _incoming(product, horizon):
    """Open purchase orders with a delivery date inside the horizon, plus overdue units."""
    today = timezone.localdate()
    arrivals, overdue = [], 0
    for po in PurchaseOrder.objects.filter(product=product, status__in=OPEN_PO_STATUSES):
        if not po.outstanding_quantity:
            continue
        if po.expected_delivery_date is None or po.expected_delivery_date < today:
            overdue += po.outstanding_quantity
            continue
        day = (po.expected_delivery_date - today).days
        if day < horizon:
            arrivals.append((day, po.outstanding_quantity))
    return arrivals, overdue


def _situation(product):
    opt = calculate_inventory_optimization(product)
    demand = opt.effective_daily_demand
    lead = max(1, int(product.supplier_lead_time_days))
    arrivals, overdue = _incoming(product, lead)
    unmet, short_days = _simulate(opt.available_stock, demand, lead, arrivals)
    return {
        "opt": opt, "demand": demand, "lead": lead, "arrivals": arrivals,
        "overdue": overdue, "unmet": unmet, "short_days": short_days,
    }


def _supplier_fit(product, supplier):
    """Can this supplier plausibly provide the item? Judged only from recorded data."""
    if supplier.delivery_records.filter(product_sku__iexact=product.sku).exists():
        return "has delivered this item before"
    categories = {c.lower() for c in supplier.products.values_list("category", flat=True) if c}
    if product.category and product.category.lower() in categories:
        return f"already supplies your {product.category} items"
    if not categories:
        return "has no items recorded yet"
    return None  # only supplies other kinds of item


def _money(value):
    return f"${value:,.2f}"


def _days(count):
    return f"{count} day" if count == 1 else f"{count} days"


def _most_urgent(workspace):
    """Product with the most purchase value at stake among items that will run out."""
    products = Product.objects.select_related("supplier")
    if workspace is not None:
        products = products.filter(workspace=workspace)
    ranked = []
    for product in products:
        situation = _situation(product)
        if situation["unmet"] > 0:
            ranked.append((situation["unmet"] * float(product.unit_price), product, situation))
    if not ranked:
        return None, None, 0
    ranked.sort(key=lambda row: -row[0])
    return ranked[0][1], ranked[0][2], len(ranked)


def build_rescue_plan(product=None, workspace=None):
    """Compare ways to survive the gap before the next delivery and suggest one."""
    source = "SupplySage Rescue Planner"
    at_risk_count = None
    if product is None:
        product, situation, at_risk_count = _most_urgent(workspace)
        if product is None:
            return {
                "type": "rescue_plan",
                "explanation": "No rescue plan is needed. Every product can last until a new order would arrive.",
                "options": [], "steps": [], "calculation_source": source,
            }
    else:
        situation = _situation(product)

    opt, demand, lead = situation["opt"], situation["demand"], situation["lead"]
    price = float(product.unit_price)
    stock = opt.available_stock
    days_left = opt.days_of_inventory_remaining
    base = {
        "type": "rescue_plan",
        "product_name": product.name,
        "sku": product.sku,
        "available_stock": stock,
        "daily_demand": demand,
        "days_left": days_left,
        "usual_supplier": product.supplier.name,
        "lead_time_days": lead,
        "days_short": situation["short_days"],
        "units_short": math.ceil(situation["unmet"]),
        "value_short": round(math.ceil(situation["unmet"]) * price, 2),
        "at_risk_count": at_risk_count,
        "calculation_source": source,
    }

    if demand <= 0:
        return {**base, "options": [], "steps": [],
                "explanation": f"{product.name} has no recorded demand, so a rescue plan cannot be calculated."}
    if situation["unmet"] <= 0:
        return {**base, "options": [], "steps": [],
                "explanation": f"{product.name} does not need a rescue plan. Stock and dated deliveries "
                               f"cover the {_days(lead)} a new order would take."}

    options = [{
        "option": "Only order from usual supplier",
        "arrives_in_days": lead, "quantity": opt.recommended_order_quantity,
        "units_short": base["units_short"], "days_short": situation["short_days"],
        "order_value": round(opt.recommended_order_quantity * price, 2),
    }]

    bridges = []
    for ranked in rank_suppliers_for_product(product):
        arrival = int(ranked.estimated_lead_time_days)
        if ranked.is_current_supplier or arrival >= lead:
            continue
        fit = _supplier_fit(product, ranked.supplier)
        if fit is None:
            continue
        # Units still unserved from the arrival day until the usual delivery lands.
        before, _ = _simulate(stock, demand, arrival,
                              [a for a in situation["arrivals"] if a[0] < arrival])
        quantity = math.ceil(situation["unmet"] - before)
        if quantity < 1:
            continue
        unmet, short_days = _simulate(
            stock, demand, lead, situation["arrivals"] + [(arrival, quantity)]
        )
        bridges.append({
            "option": f"Bridge order from {ranked.supplier.name}",
            "supplier_name": ranked.supplier.name,
            "supplier_score": ranked.composite_score,
            "why_this_supplier": fit,
            "known_fit": fit != "has no items recorded yet",
            "arrives_in_days": arrival, "quantity": quantity,
            "units_short": math.ceil(unmet - 1e-6), "days_short": short_days,
            "order_value": round(quantity * price, 2),
        })
    bridges.sort(key=lambda b: (not b["known_fit"], b["units_short"], -b["supplier_score"]))
    bridges = bridges[:2]
    options += bridges

    steps = []
    wait = lead
    if bridges:
        best = bridges[0]
        best["recommended"] = True
        wait = best["arrives_in_days"]
        main_quantity = max(0, opt.recommended_order_quantity - best["quantity"])
        steps.append(f"Today: ask {best['supplier_name']} for {best['quantity']} units "
                     f"({_money(best['order_value'])}). They {best['why_this_supplier'].replace('has ', 'have ', 1).replace('supplies', 'supply')}. "
                     "Confirm stock and price first.")
        if main_quantity:
            steps.append(f"Today: order {main_quantity} units from {product.supplier.name} "
                         f"({_money(main_quantity * price)}) for the longer term.")
        advice = (f"A bridge order from {best['supplier_name']} cuts the shortage from "
                  f"{base['units_short']} to {best['units_short']} units.")
    else:
        options[0]["recommended"] = True
        steps.append(f"Today: order {opt.recommended_order_quantity} units from {product.supplier.name} "
                     f"({_money(opt.recommended_order_quantity * price)}) and ask for the first "
                     f"{base['units_short']} units by express delivery.")
        advice = "No faster supplier for this kind of item is on record, so ask your usual supplier for express delivery."

    # Limiting sales does not create stock; it keeps some for the customers who matter most.
    first_delivery = min([wait] + [day for day, _ in situation["arrivals"]])
    daily_limit = math.floor(stock / first_delivery) if first_delivery else 0
    if days_left is not None and first_delivery > days_left:
        if daily_limit >= 1:
            steps.append(f"Until the next delivery ({_days(first_delivery)}): limit sales to about "
                         f"{daily_limit} a day and serve key customers first.")
        elif stock > 0:
            steps.append(f"Keep the last {stock} units for key customers until the next delivery.")

    assumptions = [
        f"Order values use the current unit price ({_money(price)}). Rush delivery fees are not included.",
        "Suppliers are matched by past deliveries and product category, so confirm before ordering.",
    ]
    if situation["overdue"]:
        assumptions.append(f"{situation['overdue']} units on order have no valid delivery date, "
                           "so they are not counted.")

    if stock <= 0:
        opening = f"{product.name} is out of stock"
    else:
        opening = f"{product.name} runs out in about {days_left:g} days"
    explanation = (f"{opening}, but {product.supplier.name} needs {_days(lead)}. Ordering only from them "
                   f"leaves you short for {_days(situation['short_days'])}: {base['units_short']} units "
                   f"worth {_money(base['value_short'])}. {advice}")
    return {**base, "explanation": explanation, "options": options, "steps": steps,
            "assumptions": assumptions}
