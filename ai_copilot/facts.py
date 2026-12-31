"""
Short, exact answers to simple questions: "Cooling Fan supplier name", "price of Sensor".

read() understands the simplest wordings without Gemini, so they are instant and cannot be misread.
Anything it is not sure about is left to Gemini, which uses the same "quick_fact" intent.
"""
import difflib
import re

from ai_copilot import plain_words as say
from ai_copilot.language import _DIGITS, plain_form, sound, tr
from inventory.models import Product
from inventory.optimization import calculate_inventory_optimization
from suppliers.models import Supplier

# Every fact, with the words that ask for it. Earlier lines are looked for first.
ASKED_BY = [
    ("order_quantity", r"(re)?order (quantity|qty|size)|(re)?order|restock|buy|ऑर्डर|मागव\S*|मागाव\S*|magvu|magvayche|magavu"),
    ("days_left", r"days( of)?( stock| cover)?( left| remaining)?|runs? out|running out|finish(es)?|lasts?|"
                  r"किती दिवस|संप\S*|पुरेल|पुरतील|sampel|sampnar|sampto|sampat"),
    ("delivery_days", r"lead ?time|delivery (time|days)|takes? to (arrive|come|deliver|reach)"),
    ("phone", r"(phone|mobile|contact|telephone)( number| no| details?)?|फोन( नंबर)?|मोबाईल( नंबर)?|संपर्क|नंबर"),
    ("email", r"e-?mail( address| id)?|ईमेल"),
    ("location", r"location|address|where|located|कुठे|कुठला|पत्ता"),
    ("reliability", r"reliability( score)?|reliable|विश्वासार्ह\S*"),
    ("supplier", r"suppliers?|suppl(y|ies)|vendor|पुरवठादार\S*|सप्लायर\S*|कोण देत\S*|purvathadar"),
    ("value", r"(total |stock )?(worth|value)|मूल्य"),
    ("price", r"(unit )?(price|cost|costs|rate)|किंमत|किमत|भाव|kimat|bhav"),
    ("reorder_level", r"minimum( stock| level)?"),
    ("category", r"category|प्रकार"),
    ("sku", r"sku|code|कोड"),
    ("stock", r"(current |available )?(stock|quantity|inventory)( left| available| level)?|left|available|remaining|have|"
              r"शिल्लक|साठा|स्टॉक|उरल\S*|shillak"),
]
FACTS = {fact for fact, _ in ASKED_BY} | {"daily_demand", "all_products", "all_suppliers", "total_value"}
SUPPLIER_FACTS = {"phone", "email", "location", "reliability", "delivery_days"}

FILLER = set(
    "what whats which who whos whom when is are the a an of for my our me i we you tell give show say name names named please "
    "from do does did to at it its in on and how many much will can could should s now right currently today about get there "
    "long that this units unit pieces need know want number details info information ok okay hey sir "
    "काय कोण कोणता कोणती कोणते कोणाचा आहे आहेत का मला सांगा सांग दाखवा दाखव द्या चा ची चे च्या ला साठी नाव किती कधी केव्हा आणि "
    "त्या या त्याचा त्याची त्याचे त्याला याचा याची याचे करू करावे करायचे होईल आता आज नग कृपया एका "
    "kay kon konta konti konte ahe ahet aahe ka mala sang sanga dakhva cha chi che la sathi nav kiti kadhi kevha tyacha tyachi "
    "tyache karu karave nag bol bola naav nave नावे नावं बोल बोला".split()
)
ALL = {"list", "all", "sagle", "sagale", "saglya", "sarva", "सर्व", "सगळे", "सगळ्या"}
POINTS_BACK = r"\b(it|its|this|that|tyacha|tyachi|tyache)\b|त्या(चा|ची|चे|ला)|या(चा|ची|चे|ला)"
HOW_WORDS = r"calculat\w*|comput\w*|work(ed|s)? (it |this |that )?out|कसे काढले|कसं काढलं|कशी काढली|हिशोब|kase kadhle|hishob"
HOW_TOPICS = [
    ("rescue_plan", r"rescue"), ("risk", r"risk|धोका"), ("replenishment_recommendations", r"order|ऑर्डर"),
    ("stock_status", r"days|run out|दिवस"), ("excess_inventory", r"excess"), ("financial_exposure", r"money|value|exposure"),
]


# "If there are 6 suppliers, why do you show 4?" The number is checked against the real count.
CLAIM = r"(?<![\w.])(\d{1,5})\s+(suppliers?|products?|पुरवठादार|सप्लायर\S*|उत्पादन\S*|प्रॉडक्ट\S*)"
CLAIMED = r"\b(there (are|is|were)|have|has|had|why|only|but|added|should|ahet|aahet|mag|ka)\b|आहेत|मग|फक्त|का(?!\S)"
NOT_A_CLAIM = r"\b(top|best|first|last|worst|order|reorder|buy|sold|received|units?|days?|if we|what if)\b|ऑर्डर|विकल|मिळाल"


# ---------- understanding ----------

def _claimed_count(text):
    found = re.search(CLAIM, text)
    if not found or not re.search(CLAIMED, text) or re.search(NOT_A_CLAIM, text):
        return None
    of_products = re.match(r"product|उत्पादन|प्रॉडक्ट", found.group(2))
    return {"intent": "quick_fact", "facts": ["all_products" if of_products else "all_suppliers"], "claimed": int(found.group(1))}


def _take_product(text, products):
    """Find the products named in the text. Returns them with the rest of the text."""
    found = []
    for product in sorted(products, key=lambda p: -len(p.name)):
        name = r"[\s-]+".join(map(re.escape, re.findall(r"[^\s-]+", product.name.lower())))
        sku = r"[\s-]*".join(map(re.escape, re.findall(r"[^\s-]+", product.sku.lower())))
        rest = re.sub(rf"(?<![\w-])\(?(?:{name}|{sku})(?:s|es)?\)?(?![\w-])", " ", text)
        if rest != text:
            found.append(product)
            text = rest
    if found or not re.search(r"[\u0900-\u097F]", text):
        return found, text
    words = text.split()
    best = None
    for product in products:  # "कूलिंग फॅन" is compared with Cooling Fan by sound
        size, spoken = len(product.name.split()), sound(product.name)
        for start in range(len(words) - size + 1):
            if len(spoken) >= 4 and _alike(spoken, sound(" ".join(words[start:start + size]))) >= 0.85:
                best = (product, start, size)
    if best:
        product, start, size = best
        return [product], " ".join(words[:start] + words[start + size:])
    return [], text


def _alike(first, second):
    return difflib.SequenceMatcher(None, first, second).ratio()


def _take_supplier(text, suppliers):
    for supplier in suppliers:
        full = supplier.name.lower()
        if full in text:
            return supplier, text.replace(full, " ")
    for supplier in suppliers:  # "Apex" is enough for Apex Precision Components
        first = supplier.name.lower().split()[0]
        if len(first) >= 4 and sum(s.name.lower().split()[0] == first for s in suppliers) == 1:
            rest = re.sub(rf"\b{re.escape(first)}\b", " ", text)
            if rest != text:
                return supplier, rest
    return None, text


def read(question, workspace=None, last_product=""):
    """An intent for a simple question, or None when Gemini should decide."""
    products, suppliers = Product.objects.all(), Supplier.objects.all()
    if workspace is not None:
        products, suppliers = products.filter(workspace=workspace), suppliers.filter(workspace=workspace)
    products, suppliers = list(products), list(suppliers)

    text = plain_form(question.lower().translate(_DIGITS)).replace("’", "'")
    text = re.sub(r"'s\b|s'(?=\s)", " ", text)
    text = " ".join(re.sub(r"[^\w\s\u0900-\u097F()&.-]|[.](?=\s|$)", " ", text).split())
    named, rest = _take_product(text, products)
    if not named and (claim := _claimed_count(text)):
        return claim
    if len(named) > 1:
        return None
    product, supplier = (named[0] if named else None), None
    if product is None:
        supplier, rest = _take_supplier(rest, suppliers)

    if re.search(r"what (should|can|do|must) (i|we) do\b|काय कर\S*|kay kar\w*", rest) and not re.search(ASKED_BY[0][1], rest):
        return None  # asks for advice, not for a fact
    explain = bool(re.search(HOW_WORDS, rest))
    if explain and not product and not supplier and len(rest.split()) <= 9:
        topic = next((topic for topic, words in HOW_TOPICS if re.search(words, rest)), "")
        return {"intent": "how_calculated", "topic": topic}
    rest = re.sub(HOW_WORDS, " ", rest)

    facts = []
    for fact, words in ASKED_BY:
        shorter = re.sub(rf"(?<![\w\u0900-\u097F])(?:{words})(?![\w\u0900-\u097F])", " ", rest)
        if shorter != rest:
            facts.append(fact)
            rest = shorter
    extra = set(rest.split()) - FILLER
    if not product and not supplier and "supplier" in facts and ("suppliers" in text or extra & ALL) and set(facts) <= {"supplier", "stock"}:
        return {"intent": "quick_fact", "facts": ["all_suppliers"]} if extra <= ALL else None
    if extra:
        return None  # it says something more, so let Gemini read the whole question

    if product is None and supplier is None:
        wanted = next((p for p in products if p.sku == last_product), None) if last_product else None
        short = len(text.split()) <= 3 and set(facts) <= SUPPLIER_FACTS | {"supplier", "price", "sku", "category"}  # "supplier name?"
        if not facts or not wanted or not (short or re.search(POINTS_BACK, question.lower())):
            # "supplier names", with no product in sight, asks for all of them
            return {"intent": "quick_fact", "facts": ["all_suppliers"]} if facts == ["supplier"] else None
        product = wanted
    if not facts:
        if explain:
            facts = ["days_left", "order_quantity"]
        elif re.search(r"\b(how (many|much)|kiti)\b|किती", text):
            facts = ["stock"]
        else:
            return {"intent": "stock_status", "product": product.sku} if product else None
    if supplier and not set(facts) <= SUPPLIER_FACTS | {"supplier"}:
        return None
    return {"intent": "quick_fact", "facts": facts, "explain": explain,
            "product": product.sku if product else "", "supplier": supplier.name if supplier else ""}


# ---------- answering ----------

def _tidy(facts):
    """Leave out what another sentence in the same answer already says."""
    facts = list(dict.fromkeys(facts))
    if SUPPLIER_FACTS & set(facts):
        facts = [f for f in facts if f != "supplier"]
    if "order_quantity" in facts:
        facts = [f for f in facts if f not in ("price", "stock")]
    return facts


def _supplier_sentence(fact, supplier, names):
    if fact == "phone":
        return tr("Call {person} at {supplier} on {phone}.", person=supplier.contact_person, supplier=supplier.name,
                  phone=supplier.phone), supplier.phone
    if fact == "email":
        return tr("Email {person} at {supplier}: {email}", person=supplier.contact_person, supplier=supplier.name,
                  email=supplier.email), supplier.email
    if fact == "location":
        return tr("{supplier} is in {place}.", supplier=supplier.name, place=supplier.location), supplier.location
    if fact == "reliability":
        score = f"{float(supplier.reliability_score):g}%"
        return tr("{supplier} has a reliability score of {score}.", supplier=supplier.name, score=score), score
    if fact == "delivery_days":
        time = say.count(supplier.average_delivery_time, "day")
        return tr("{supplier} usually delivers in {time}.", supplier=supplier.name, time=time), time
    if not names:
        return tr("{supplier} does not supply any of your products yet.", supplier=supplier.name), ""
    listed = ", ".join(names[:20])
    return tr("{supplier} supplies {products}.", supplier=supplier.name, products=listed), listed


def _product_sentence(fact, product, plan):
    """One sentence, the part of it to make bold, and how it was worked out (only for estimates)."""
    name, stock, supplier = product.name, int(product.current_stock or 0), product.supplier if product.supplier_id else None
    units = say.count(stock, "unit")
    demand, lead = plan.effective_daily_demand, int(product.supplier_lead_time_days or 0)
    no_supplier = tr("No supplier is set for {name}.", name=name), "", []
    if fact == "supplier":
        return (tr("The supplier for {name} is {supplier}.", name=name, supplier=supplier.name), supplier.name, []) if supplier else no_supplier
    if fact == "delivery_days":
        time = say.count(lead, "day")
        return (tr("{name} takes {time} to arrive from {supplier}.", name=name, time=time, supplier=supplier.name), time, []) if supplier else no_supplier
    if fact in SUPPLIER_FACTS:
        return (*_supplier_sentence(fact, supplier, []), []) if supplier else no_supplier
    if fact == "price":
        price = say.money(product.unit_price)
        return tr("{name} costs {price} per unit.", name=name, price=price), price, []
    if fact in ("value", "total_value"):
        value = say.money(stock * product.unit_price)
        return tr("Your {units} of {name} are worth {value}.", units=units, name=name, value=value), value, []
    if fact == "category":
        return tr("{name} is in the {category} category.", name=name, category=product.category), product.category, []
    if fact == "sku":
        return tr("The code for {name} is {sku}.", name=name, sku=product.sku), product.sku, []
    if fact == "reorder_level":
        level = say.count(int(product.reorder_level or 0), "unit")
        return tr("The reorder level for {name} is {level}. You have {units} now.", name=name, level=level, units=units), level, []
    if fact == "daily_demand":
        rate = f"{demand:.1f}".rstrip("0").rstrip(".")
        return tr("About {n} units of {name} go out each day.", n=rate, name=name), rate, [
            tr("This is the higher of your past daily average and the 7-day forecast.")]

    if fact == "days_left":
        left = plan.days_of_inventory_remaining
        if stock <= 0:
            return tr("{name} is out of stock.", name=name), "", []
        if left is None:
            return tr("No daily sales are recorded for {name}, so I can't tell when it will run out.", name=name), "", []
        time = say.days(left)
        text = tr("{name} will run out in {time}.", name=name, time=time)
        if left < lead:
            text += " " + tr("A new order takes {time} to arrive, so order now.", time=say.count(lead, "day"))
        return text, time, [tr("{stock} units ÷ about {rate} going out a day = {days} days.",
                               stock=plan.available_stock, rate=f"{demand:.1f}", days=f"{left:g}")]

    if fact == "order_quantity":
        if not plan.needs_replenishment:
            return tr("{name} does not need a new order right now. You have {units}.", name=name, units=units), "", [
                tr("You have {position} units in stock or on the way. A new order is needed at {point}.",
                   position=plan.available_stock + plan.in_transit_stock, point=f"{plan.dynamic_reorder_point:,.0f}")]
        amount = plan.recommended_order_quantity
        shown, cost = say.count(amount, "unit"), say.money(amount * product.unit_price)
        text = tr("Order {units} of {name} from {supplier}, about {cost}.", units=shown, name=name, cost=cost,
                  supplier=supplier.name) if supplier else tr("Order {units} of {name}, about {cost}.", units=shown, name=name, cost=cost)
        return text, shown, [
            tr("While you wait {lead} days, about {need} units go out. Adding {safety} spare units gives a safe level of {point}.",
               lead=lead, need=f"{plan.lead_time_demand:,.0f}", safety=f"{plan.safety_stock:,.0f}", point=f"{plan.dynamic_reorder_point:,.0f}"),
            tr("{point} safe level - {position} you have or are waiting for + {batch} (one cost-efficient batch) = about {amount}.",
               point=f"{plan.dynamic_reorder_point:,.0f}", position=plan.available_stock + plan.in_transit_stock,
               batch=f"{plan.eoq:,}", amount=f"{amount:,}")]

    if stock <= 0:
        return tr("{name} is out of stock.", name=name), "", []
    return tr("You have {units} of {name}.", units=units, name=name), units, []


def _whole_workspace(fact, products, suppliers, claimed=None, workspace=None):
    if fact == "all_suppliers":
        rows, things = suppliers, say.count(len(suppliers), "supplier")
    elif fact == "total_value":
        value = say.money(sum(p.current_stock * p.unit_price for p in products))
        return tr("All your stock is worth {value}.", value=value), value, []
    else:
        rows, things = products, say.count(len(products), "product")
    title = tr("You have {things}.", things=things)
    if claimed is not None and claimed != len(rows):
        title = tr("You have {things}, not {claimed}.", things=things, claimed=claimed)
        if claimed > len(rows) and workspace is not None:
            title += " " + tr("I can only see {account}. If you added more in another account, they are not counted here.",
                              account=workspace.name)
    elif claimed is not None:
        title = tr("Yes, you have {things}.", things=things)
    return title, "", [row.name for row in rows[:30]] + ([tr("and {n} more", n=len(rows) - 30)] if len(rows) > 30 else [])


def answer_facts(facts, product=None, supplier=None, workspace=None, explain=False, claimed=None):
    products, suppliers = Product.objects.order_by("name"), Supplier.objects.order_by("name")
    if workspace is not None:
        products, suppliers = products.filter(workspace=workspace), suppliers.filter(workspace=workspace)
    sentences, bold, how, lines = [], [], [], []
    plan = calculate_inventory_optimization(product) if product else None
    for fact in _tidy(facts):
        steps = []
        if product:
            text, key, steps = _product_sentence(fact, product, plan)
        elif supplier:
            text, key = _supplier_sentence(fact, supplier, [p.name for p in products if p.supplier_id == supplier.id])
        else:
            text, key, rows = _whole_workspace(fact, list(products), list(suppliers), claimed, workspace)
            lines += rows
        if text not in sentences:
            sentences.append(text)
            bold += [key] if key else []
            how += steps
    return {
        "type": "fact",
        "facts": facts,
        "explanation": " ".join(sentences),
        "bold": bold,
        "lines": lines,
        "how": how,
        "show_how": bool(explain and how),
        **({"product_id": product.id, "sku": product.sku, "product_name": product.name} if product else {}),
    }


# "Which product is the most expensive?" and similar questions with one winner.
RANKED_BY = {
    ("price", "highest"): "{name} has the highest price: {value} per unit.",
    ("price", "lowest"): "{name} has the lowest price: {value} per unit.",
    ("stock", "highest"): "{name} has the most stock: {value}.",
    ("stock", "lowest"): "{name} has the least stock: {value}.",
    ("value", "highest"): "{name} holds the most money: {value} of stock.",
    ("value", "lowest"): "{name} holds the least money: {value} of stock.",
    ("days_left", "highest"): "{name} will last the longest: {value}.",
    ("days_left", "lowest"): "{name} will run out first: {value} left.",
    ("daily_demand", "highest"): "{name} sells the fastest: {value} units a day.",
    ("daily_demand", "lowest"): "{name} sells the slowest: {value} units a day.",
    ("delivery_days", "highest"): "{name} is the slowest supplier: {value} to deliver.",
    ("delivery_days", "lowest"): "{name} is the fastest supplier: {value} to deliver.",
    ("reliability", "highest"): "{name} is the most reliable supplier: {value}.",
    ("reliability", "lowest"): "{name} is the least reliable supplier: {value}.",
}


def answer_ranking(by, order, workspace=None):
    of_suppliers = by in ("delivery_days", "reliability")
    rows = (Supplier if of_suppliers else Product).objects.order_by("name")
    if workspace is not None:
        rows = rows.filter(workspace=workspace)
    measure = {
        "price": lambda p: p.unit_price, "stock": lambda p: p.current_stock, "value": lambda p: p.current_stock * p.unit_price,
        "days_left": lambda p: calculate_inventory_optimization(p).days_of_inventory_remaining,
        "daily_demand": lambda p: calculate_inventory_optimization(p).effective_daily_demand,
        "delivery_days": lambda s: s.average_delivery_time, "reliability": lambda s: s.reliability_score,
    }[by]
    scored = [(value, row) for value, row in ((measure(row), row) for row in rows) if value is not None]
    if not scored:
        return {"type": "fact", "explanation": tr("There is nothing to compare yet."), "bold": [], "lines": [], "how": []}
    value, best = (max if order == "highest" else min)(scored, key=lambda pair: pair[0])
    shown = {
        "price": say.money, "value": say.money, "stock": lambda v: say.count(v, "unit"), "days_left": say.days,
        "daily_demand": lambda v: f"{v:.1f}", "delivery_days": lambda v: say.count(v, "day"), "reliability": lambda v: f"{float(v):g}%",
    }[by](value)
    return {
        "type": "fact", "explanation": tr(RANKED_BY[by, order], name=best.name, value=shown), "bold": [best.name], "lines": [], "how": [],
        **({} if of_suppliers else {"product_id": best.id, "sku": best.sku, "product_name": best.name}),
    }
