"""
Stockout rescue plan: what to do when an item runs out before its next delivery.

Every number comes from live workspace data. Nothing here calls Gemini, and
nothing is ordered automatically.
"""
import copy
import math

from django.utils import timezone

from ai_copilot.language import tr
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


def _incoming(product, horizon, delay=0):
    """
    Open purchase orders with a delivery date inside the horizon, plus overdue units.
    delay moves the orders of the usual supplier that many days later.
    """
    today = timezone.localdate()
    arrivals, overdue = [], 0
    for po in PurchaseOrder.objects.filter(product=product, status__in=OPEN_PO_STATUSES):
        if not po.outstanding_quantity:
            continue
        if po.expected_delivery_date is None or po.expected_delivery_date < today:
            overdue += po.outstanding_quantity
            continue
        day = (po.expected_delivery_date - today).days + (delay if po.supplier_id == product.supplier_id else 0)
        if day < horizon:
            arrivals.append((day, po.outstanding_quantity))
    return arrivals, overdue


def with_delay(product, days):
    """The same product, not saved, as if its usual supplier needs this many extra days."""
    late = copy.copy(product)
    late.supplier_lead_time_days = int(product.supplier_lead_time_days) + days
    return late


def _situation(product, delay=0):
    opt = calculate_inventory_optimization(product)
    demand = opt.effective_daily_demand
    lead = max(1, int(product.supplier_lead_time_days))
    arrivals, overdue = _incoming(product, lead, delay)
    unmet, short_days = _simulate(opt.available_stock, demand, lead, arrivals)
    return {
        "opt": opt, "demand": demand, "lead": lead, "arrivals": arrivals,
        "overdue": overdue, "unmet": unmet, "short_days": short_days,
    }


def _supplier_fit(product, supplier):
    """Can this supplier plausibly provide the item? Judged only from recorded data."""
    if supplier.delivery_records.filter(product_sku__iexact=product.sku).exists():
        return tr("They have delivered this item before.")
    categories = {c.lower() for c in supplier.products.values_list("category", flat=True) if c}
    if product.category and product.category.lower() in categories:
        return tr("They already supply your {category} items.", category=product.category)
    if not categories:
        return tr("They have no items recorded yet.")
    return None  # only supplies other kinds of item


def _money(value):
    return f"${value:,.2f}"


def _days(count):
    return f"{count} {tr('day') if count == 1 else tr('days')}"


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


def build_rescue_plan(product=None, workspace=None, delay=0):
    """
    Compare ways to survive the gap before the next delivery and suggest one.
    delay is the extra days a late supplier has announced for this product.
    """
    source = "SupplySage Rescue Planner"
    at_risk_count = None
    if product is None:
        product, situation, at_risk_count = _most_urgent(workspace)
        if product is None:
            return {
                "type": "rescue_plan",
                "explanation": tr("No rescue plan is needed. Every product can last until a new order would arrive."),
                "options": [], "steps": [], "calculation_source": source,
            }
    else:
        product = with_delay(product, delay) if delay else product
        situation = _situation(product, delay)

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
                "explanation": tr("{name} has no recorded demand, so a rescue plan cannot be calculated.", name=product.name)}
    if situation["unmet"] <= 0:
        return {**base, "options": [], "steps": [],
                "explanation": tr("{name} does not need a rescue plan. Stock and dated deliveries "
                                  "cover the {lead} a new order would take.", name=product.name, lead=_days(lead))}

    options = [{
        "option": tr("Only order from usual supplier"), "supplier_id": product.supplier_id,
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
            "option": tr("Bridge order from {supplier}", supplier=ranked.supplier.name),
            "supplier_id": ranked.supplier.id, "supplier_name": ranked.supplier.name,
            "supplier_score": ranked.composite_score,
            "why_this_supplier": fit,
            "known_fit": fit != tr("They have no items recorded yet."),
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
        steps.append(tr("Today: ask {supplier} for {quantity} units ({cost}). {fit} Confirm stock and price first.",
                        supplier=best["supplier_name"], quantity=best["quantity"], cost=_money(best["order_value"]),
                        fit=best["why_this_supplier"]))
        if main_quantity:
            steps.append(tr("Today: order {quantity} units from {supplier} ({cost}) for the longer term.",
                            quantity=main_quantity, supplier=product.supplier.name, cost=_money(main_quantity * price)))
        advice = tr("A bridge order from {supplier} cuts the shortage from {before} to {after} units.",
                    supplier=best["supplier_name"], before=base["units_short"], after=best["units_short"])
    else:
        options[0]["recommended"] = True
        steps.append(tr("Today: order {quantity} units from {supplier} ({cost}) and ask for the first {short} units "
                        "by express delivery.", quantity=opt.recommended_order_quantity, supplier=product.supplier.name,
                        cost=_money(opt.recommended_order_quantity * price), short=base["units_short"]))
        advice = tr("No faster supplier for this kind of item is on record, so ask your usual supplier for express delivery.")

    # Limiting sales does not create stock; it keeps some for the customers who matter most.
    first_delivery = min([wait] + [day for day, _ in situation["arrivals"]])
    daily_limit = math.floor(stock / first_delivery) if first_delivery else 0
    if days_left is not None and first_delivery > days_left:
        if daily_limit >= 1:
            steps.append(tr("Until the next delivery ({time}): limit sales to about {limit} a day and serve key "
                            "customers first.", time=_days(first_delivery), limit=daily_limit))
        elif stock > 0:
            steps.append(tr("Keep the last {stock} units for key customers until the next delivery.", stock=stock))

    assumptions = [
        tr("Order values use the current unit price ({price}). Rush delivery fees are not included.", price=_money(price)),
        tr("Suppliers are matched by past deliveries and product category, so confirm before ordering."),
    ]
    if situation["overdue"]:
        assumptions.append(tr("{n} units on order have no valid delivery date, so they are not counted.",
                              n=situation["overdue"]))

    if stock <= 0:
        opening = tr("{name} is out of stock, but {supplier} needs {lead}.",
                     name=product.name, supplier=product.supplier.name, lead=_days(lead))
    else:
        opening = tr("{name} runs out in about {left} days, but {supplier} needs {lead}.",
                     name=product.name, left=f"{days_left:g}", supplier=product.supplier.name, lead=_days(lead))
    gap = tr("Ordering only from them leaves you short for {gap}: {short} units worth {cost}.",
             gap=_days(situation["short_days"]), short=base["units_short"], cost=_money(base["value_short"]))
    explanation = f"{opening} {gap} {advice}"
    return {**base, "explanation": explanation, "options": options, "steps": steps,
            "assumptions": assumptions}
