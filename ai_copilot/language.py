"""
Answers in the language of the question: Marathi for Marathi, English for English.

Sentences are translated here, never by an AI, so numbers and names cannot change.
English text is the key; a sentence without a translation is shown in English.
"""
import re
from contextlib import contextmanager
from contextvars import ContextVar

ENGLISH, MARATHI = "en", "mr"
_current = ContextVar("answer_language", default=ENGLISH)
missing = set()  # filled when a translation is absent; the tests check that it stays empty

# Marathi typed in English letters, such as "Sensor kadhi sampel?"
ROMAN_MARATHI = set(
    "kadhi kevha kiti sampel sampnar sampto samptoy sampat ahe aahe ahet aahet kay kaay karu karave karayche "
    "sathi mala malaa dakhva dakhav sanga sang konta konte konti pahije kami shillak magvu magvayche magavu "
    "magva yojana purvathadar namaskar dhanyavad dhanyawad maza majha majhya aaplya konakadun vikle vikale "
    "che cha chya nav naav nave bol bola kon kuthe kasa kase kashi mag aani ani amche aamche tumche "
    "milale dhoka jokhim ushir saglya sagle bachav bhav kimat nahi nako hoy".split()
)


def detect(text):
    """'mr' or 'en', or None when the message fits both (a product name, a number, 'ok')."""
    if re.search(r"[\u0900-\u097F]", text):
        return MARATHI
    words = re.findall(r"[a-z]+", text.lower())
    if any(word in ROMAN_MARATHI for word in words):
        return MARATHI
    return ENGLISH if len(words) >= 3 else None


@contextmanager
def use(language):
    token = _current.set(language)
    try:
        yield
    finally:
        _current.reset(token)


def current():
    return _current.get()


def tr(text, /, **values):
    """Translate a sentence, then fill in its {values}."""
    if current() == MARATHI:
        if text not in TRANSLATIONS:
            missing.add(text)
        text = TRANSLATIONS.get(text, text)
    return text.format(**values) if values else text


# ---------- reading English product names written in Marathi script ----------

_CONSONANTS = dict(zip(
    "कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहळ",
    "k kh g gh n ch chh j jh n t th d dh n t th d dh n p f b bh m y r l v sh sh s h l".split(),
))
_VOWELS = dict(zip("अआइईउऊएऐओऔऑॲऍ", "a a i i u u e ai o au o a a".split()))
_SIGNS = dict(zip("ािीुूेैोौॉॅृं", "a i i u u e ai o au o a ri n".split()))
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_LETTERS = {**_CONSONANTS, **_VOWELS, **_SIGNS}


def to_latin(text):
    """'सेन्सर' -> 'sensr', '१०३' -> '103'. Text already in English letters is unchanged."""
    return "".join(_LETTERS.get(ch, "" if "\u0900" <= ch <= "\u097F" else ch) for ch in text.translate(_DIGITS))


def plain_form(text):
    """'सेन्सरचा' or 'सेन्सरसाठी' -> 'सेन्सर': removes Marathi endings such as 'of' and 'for'."""
    return re.sub(r"([\u0900-\u097F]{3,}?)(साठी|बद्दल|विषयी|मध्ये|कडून|कडे|च्या|चा|ची|चे|चं|ला|ने)(?![\u0900-\u097F])", r"\1", text)


def sound(text):
    """Rough spelling by sound, so 'kuling fan' and 'Cooling Fan' compare as equal."""
    text = re.sub(r"[^a-z0-9]", "", to_latin(text.lower()))
    for old, new in (("ph", "f"), ("ck", "k"), ("ce", "se"), ("ci", "si"), ("ch", "%"), ("c", "k"), ("%", "ch"), ("wr", "r"),
                     ("w", "v"), ("x", "ks"), ("q", "k"), ("z", "j"), ("ee", "i"), ("ea", "i"), ("oo", "u"), ("y", "i")):
        text = text.replace(old, new)
    return re.sub(r"(.)\1+", r"\1", text)


TRANSLATIONS = {
    # words
    "unit": "नग", "units": "नग", "day": "दिवस", "days": "दिवस", "product": "उत्पादन", "products": "उत्पादने",
    "about 1 day": "सुमारे 1 दिवस", "about {n} days": "सुमारे {n} दिवस", "less than a day": "एक दिवसापेक्षा कमी",
    "an unknown time": "किती दिवस ते माहीत नाही",

    # stock
    "{name} is out of stock. Order now.": "{name} चा साठा संपला आहे. आत्ताच ऑर्डर करा.",
    "{name} has {stock} units. No daily demand is recorded, so run-out time cannot be estimated.":
        "{name} चे {stock} नग आहेत. रोजची विक्री नोंदवलेली नाही, त्यामुळे साठा कधी संपेल ते सांगता येत नाही.",
    "{name} has {stock} units, about {days} days of cover. That is less than its {lead}-day supplier lead time, so order now.":
        "{name} चे {stock} नग शिल्लक आहेत आणि ते सुमारे {days} दिवस पुरतील. नवीन माल यायला {lead} दिवस लागतात, म्हणून आत्ताच ऑर्डर करा.",
    "{name} has {stock} units, at or below its reorder level of {level}. Reorder soon.":
        "{name} चे {stock} नग शिल्लक आहेत. पुन्हा ऑर्डर करण्याची पातळी {level} आहे, म्हणून लवकरच ऑर्डर करा.",
    "{name} has {stock} units, about {days} days of cover. Stock is healthy.":
        "{name} चे {stock} नग शिल्लक आहेत आणि ते सुमारे {days} दिवस पुरतील. साठा पुरेसा आहे.",
    "There are no products in your workspace yet.": "तुमच्याकडे अजून एकही उत्पादन जोडलेले नाही.",
    "Your product has enough stock.": "तुमच्या उत्पादनाचा साठा पुरेसा आहे.",
    "All {n} of your products have enough stock.": "तुमच्या सर्व {n} उत्पादनांचा साठा पुरेसा आहे.",
    "{low} of your {products} needs attention. Stock is low or will run out before a new order can arrive.":
        "तुमच्या {n} पैकी {low} उत्पादनाकडे लक्ष द्या. साठा कमी आहे किंवा नवीन माल येण्याआधी संपेल.",
    "{low} of your {products} need attention. Stock is low or will run out before a new order can arrive.":
        "तुमच्या {n} पैकी {low} उत्पादनांकडे लक्ष द्या. साठा कमी आहे किंवा नवीन माल येण्याआधी संपेल.",

    # orders, suppliers, deliveries
    "1 product needs a new order.": "1 उत्पादनाची नवीन ऑर्डर द्यायला हवी.",
    "{n} products need a new order.": "{n} उत्पादनांची नवीन ऑर्डर द्यायला हवी.",
    "Nothing needs a new order right now.": "सध्या कशाचीही ऑर्डर देण्याची गरज नाही.",
    "Your suppliers, best first. Where there are no recorded deliveries, the order uses the reliability score you entered.":
        "तुमचे पुरवठादार, सर्वात चांगला आधी. जिथे डिलिव्हरीची नोंद नाही, तिथे तुम्ही दिलेला विश्वासार्हता गुण वापरला आहे.",
    "You have no suppliers yet.": "तुमच्याकडे अजून एकही पुरवठादार जोडलेला नाही.",
    "1 shipment is running late.": "1 डिलिव्हरी उशिरा येत आहे.",
    "{n} shipments are running late.": "{n} डिलिव्हरी उशिरा येत आहेत.",
    "No shipments are late right now.": "सध्या एकही डिलिव्हरी उशिरा नाही.",
    "Find backup stock now, because this delay can cause a shortage.": "या उशिरामुळे माल कमी पडू शकतो, म्हणून आत्ताच पर्यायी माल शोधा.",
    "Keep an eye on this delivery.": "या डिलिव्हरीवर लक्ष ठेवा.",
    "1 product has more than 90 days of stock.": "1 उत्पादनाचा साठा 90 दिवसांपेक्षा जास्त पुरेल इतका आहे.",
    "{n} products have more than 90 days of stock.": "{n} उत्पादनांचा साठा 90 दिवसांपेक्षा जास्त पुरेल इतका आहे.",
    "No product has more than 90 days of stock.": "कोणत्याही उत्पादनाचा साठा 90 दिवसांपेक्षा जास्त नाही.",

    # risk
    "Out of {products}, {high} at high risk and {medium} at medium risk of running out.":
        "{n} उत्पादनांपैकी {high_n} संपण्याचा धोका जास्त, तर {medium_n} संपण्याचा धोका मध्यम आहे.",
    "{name} is at high risk of running out.": "{name} संपण्याचा धोका जास्त आहे.",
    "{name} is at medium risk of running out.": "{name} संपण्याचा धोका मध्यम आहे.",
    "{name} is at low risk of running out.": "{name} संपण्याचा धोका कमी आहे.",
    "There is no stock available to sell.": "विकण्यासाठी साठा शिल्लक नाही.",
    "Stock lasts {left}, less than the {lead} a delivery takes.": "साठा {left} पुरेल, पण माल यायला {lead} लागतात.",
    "Stock lasts {left}, more than the {lead} a delivery takes.": "साठा {left} पुरेल आणि माल यायला {lead} लागतात.",
    "Stock ({stock}) is at or below your reorder level ({level}).": "साठा ({stock}) पुन्हा ऑर्डर करण्याच्या पातळीवर ({level}) किंवा त्याखाली आहे.",
    "You need about {need} units while waiting for a delivery, but your reorder level is only {level}.":
        "माल येईपर्यंत सुमारे {need} नग लागतील, पण पुन्हा ऑर्डर करण्याची पातळी फक्त {level} आहे.",
    "Daily sales go up and down a lot, so they are hard to predict.": "रोजची विक्री खूप कमी-जास्त होते, त्यामुळे अंदाज लावणे कठीण आहे.",
    "{supplier} has a low reliability score ({score}%).": "{supplier} चा विश्वासार्हता गुण कमी आहे ({score}%).",
    "Order now from {supplier}.": "{supplier} कडून आत्ताच ऑर्डर करा.",
    'Ask me "What should I do about {name}?" for a full rescue plan.': 'पूर्ण बचाव योजनेसाठी मला विचारा: "{name} साठी काय करू?"',
    "Check daily sales closely and plan the next order soon.": "रोजच्या विक्रीवर लक्ष ठेवा आणि पुढची ऑर्डर लवकर ठरवा.",
    "Pause new orders until stock comes down.": "साठा कमी होईपर्यंत नवीन ऑर्डर थांबवा.",
    "No action needed right now.": "सध्या काहीही करण्याची गरज नाही.",
    "Raise the reorder level from {level} to about {need}.": "पुन्हा ऑर्डर करण्याची पातळी {level} वरून सुमारे {need} करा.",

    # money
    "Your stock is worth {total}. {risk} of it is in products at risk of running out.":
        "तुमच्या साठ्याची किंमत {total} आहे. त्यातील {risk} किमतीचा माल संपण्याचा धोका असलेल्या उत्पादनांचा आहे.",
    "Your {name} stock is worth {total}. {name} is at risk of running out.": "तुमच्या {name} साठ्याची किंमत {total} आहे. {name} संपण्याचा धोका आहे.",
    "Your {name} stock is worth {total}. {name} is not at risk of running out.": "तुमच्या {name} साठ्याची किंमत {total} आहे. {name} संपण्याचा धोका नाही.",

    # what if
    "If nothing unusual happens": "सर्व काही नेहमीप्रमाणे राहिले",
    "If demand rises {pct}%": "मागणी {pct}% वाढली", "If demand falls {pct}%": "मागणी {pct}% कमी झाली",
    "If the supplier is {late} late": "पुरवठादाराला {late} उशीर झाला",
    "If demand rises {pct}% and the supplier is {late} late": "मागणी {pct}% वाढली आणि पुरवठादाराला {late} उशीर झाला",
    "If demand falls {pct}% and the supplier is {late} late": "मागणी {pct}% कमी झाली आणि पुरवठादाराला {late} उशीर झाला",
    "{case}, {name} is almost certain to run out in the next {time}.": "{case}, तर पुढच्या {time}ांत {name} जवळजवळ नक्की संपेल.",
    "{case}, {name} is likely to run out in the next {time}.": "{case}, तर पुढच्या {time}ांत {name} संपण्याची शक्यता जास्त आहे.",
    "{case}, {name} is at some risk of running out in the next {time}.": "{case}, तर पुढच्या {time}ांत {name} संपण्याचा थोडा धोका आहे.",
    "{case}, {name} is unlikely to run out in the next {time}.": "{case}, तरी पुढच्या {time}ांत {name} संपण्याची शक्यता कमी आहे.",
    "You would be short about {short}, worth {cost}.": "सुमारे {short} कमी पडतील, ज्यांची किंमत {cost} आहे.",
    "SupplySage ordering cuts the {name} shortage from about {old} to {new_units}.":
        "SupplySage पद्धतीने ऑर्डर केल्यास {name} ची कमतरता सुमारे {old} वरून {new} नगांवर येते.",
    "Here, traditional ordering does better for {name}: about {old} units short, against {new} with SupplySage.":
        "इथे {name} साठी पारंपरिक पद्धत चांगली ठरते: सुमारे {old} नग कमी पडतात, तर SupplySage पद्धतीने {new}.",
    "Both ways leave {name} about {old_units} short, because the next delivery is too far away. Ask me for a rescue plan for {name} instead.":
        "दोन्ही पद्धतींत {name} चे सुमारे {old} नग कमी पडतात, कारण पुढची डिलिव्हरी खूप उशिरा आहे. त्याऐवजी {name} साठी बचाव योजना विचारा.",
    "Both ways keep {name} in stock for this period.": "दोन्ही पद्धतींत या काळात {name} चा साठा पुरतो.",

    # rescue plan
    "No rescue plan is needed. Every product can last until a new order would arrive.":
        "बचाव योजनेची गरज नाही. नवीन माल येईपर्यंत प्रत्येक उत्पादन पुरेल.",
    "{name} has no recorded demand, so a rescue plan cannot be calculated.": "{name} ची विक्री नोंदवलेली नाही, त्यामुळे बचाव योजना काढता येत नाही.",
    "{name} does not need a rescue plan. Stock and dated deliveries cover the {lead} a new order would take.":
        "{name} साठी बचाव योजनेची गरज नाही. नवीन माल यायला {lead} लागतात आणि तोपर्यंत साठा पुरेल.",
    "Only order from usual supplier": "फक्त नेहमीच्या पुरवठादाराकडून ऑर्डर",
    "Bridge order from {supplier}": "{supplier} कडून तातडीची ऑर्डर",
    "They have delivered this item before.": "त्यांनी हा माल आधी दिला आहे.",
    "They already supply your {category} items.": "ते तुम्हाला {category} चा माल आधीपासून देतात.",
    "They have no items recorded yet.": "त्यांच्या मालाची अजून नोंद नाही.",
    "Today: ask {supplier} for {quantity} units ({cost}). {fit} Confirm stock and price first.":
        "आज: {supplier} कडे {quantity} नग मागा ({cost}). {fit} आधी साठा आणि किंमत विचारून घ्या.",
    "Today: order {quantity} units from {supplier} ({cost}) for the longer term.": "आज: पुढच्या काळासाठी {supplier} कडून {quantity} नग ऑर्डर करा ({cost}).",
    "A bridge order from {supplier} cuts the shortage from {before} to {after} units.":
        "{supplier} कडून तातडीची ऑर्डर दिल्यास कमतरता {before} वरून {after} नगांवर येते.",
    "Today: order {quantity} units from {supplier} ({cost}) and ask for the first {short} units by express delivery.":
        "आज: {supplier} कडून {quantity} नग ऑर्डर करा ({cost}) आणि पहिले {short} नग लवकर पाठवायला सांगा.",
    "No faster supplier for this kind of item is on record, so ask your usual supplier for express delivery.":
        "या प्रकारचा माल लवकर देणारा दुसरा पुरवठादार नोंदीत नाही, म्हणून नेहमीच्या पुरवठादाराला लवकर डिलिव्हरी करायला सांगा.",
    "Until the next delivery ({time}): limit sales to about {limit} a day and serve key customers first.":
        "पुढची डिलिव्हरी येईपर्यंत ({time}): दिवसाला सुमारे {limit} नगच विका आणि महत्त्वाच्या ग्राहकांना आधी द्या.",
    "Keep the last {stock} units for key customers until the next delivery.": "पुढची डिलिव्हरी येईपर्यंत शेवटचे {stock} नग महत्त्वाच्या ग्राहकांसाठी ठेवा.",
    "Order values use the current unit price ({price}). Rush delivery fees are not included.":
        "ऑर्डरची किंमत सध्याच्या दराने ({price}) काढली आहे. तातडीच्या डिलिव्हरीचा खर्च यात नाही.",
    "Suppliers are matched by past deliveries and product category, so confirm before ordering.":
        "पुरवठादार आधीच्या डिलिव्हरी आणि मालाच्या प्रकारावरून निवडले आहेत, म्हणून ऑर्डर देण्याआधी खात्री करा.",
    "{n} units on order have no valid delivery date, so they are not counted.": "ऑर्डर केलेल्या {n} नगांची डिलिव्हरीची तारीख नाही, म्हणून ते मोजलेले नाहीत.",
    "{name} is out of stock, but {supplier} needs {lead}.": "{name} चा साठा संपला आहे, पण {supplier} ला माल द्यायला {lead} लागतात.",
    "{name} runs out in about {left} days, but {supplier} needs {lead}.": "{name} सुमारे {left} दिवसांत संपेल, पण {supplier} ला माल द्यायला {lead} लागतात.",
    "Ordering only from them leaves you short for {gap}: {short} units worth {cost}.":
        "फक्त त्यांच्याकडून ऑर्डर केल्यास {gap} माल कमी पडेल: {short} नग, किंमत {cost}.",

    # conversation
    "Hi! I can check your stock, warn you about shortages and tell you what to order. What would you like to know?":
        "नमस्कार! मी तुमचा साठा तपासू शकतो, काय कमी पडणार आहे ते सांगू शकतो आणि काय ऑर्डर करायचे ते सुचवू शकतो. तुम्हाला काय जाणून घ्यायचे आहे?",
    "You're welcome! Ask me any time.": "तुमचे स्वागत आहे! कधीही विचारा.",
    "I'm your stock assistant. Ask in your own words, by typing or by voice. For example:":
        "मी तुमचा साठा सहाय्यक आहे. तुमच्या शब्दांत विचारा, लिहून किंवा बोलून. उदाहरणार्थ:",
    "What is running low?": "काय कमी आहे?", "What should we reorder?": "काय ऑर्डर करू?",
    "Give me a rescue plan for my most urgent product": "सर्वात तातडीच्या उत्पादनासाठी बचाव योजना द्या",
    "Sorry, I didn't catch that. Could you say it another way?": "माफ करा, मला नीट समजले नाही. दुसऱ्या शब्दांत सांगाल का?",
    "I'm best at questions about your stock, suppliers, orders and deliveries. Try one of these:":
        "मी तुमचा साठा, पुरवठादार, ऑर्डर आणि डिलिव्हरी याबद्दल मदत करू शकतो. यापैकी काहीतरी विचारून पाहा:",
    "Which product do you mean? Say its name or code, for example Sensor.": "तुम्हाला कोणते उत्पादन म्हणायचे आहे? नाव किंवा कोड सांगा, उदाहरणार्थ Sensor.",
    "You don't have any products yet. Add one on the Inventory page, then ask me again.":
        "तुमच्याकडे अजून एकही उत्पादन नाही. Inventory पेजवर एक जोडा आणि मला पुन्हा विचारा.",
    "Which product do you mean?": "तुम्हाला कोणते उत्पादन म्हणायचे आहे?",
    'I found more than one match for "{text}": {names}. Which one do you mean?': '"{text}" साठी एकापेक्षा जास्त उत्पादने सापडली: {names}. यापैकी कोणते?',
    'I couldn\'t find "{text}" in your inventory. Did you mean one of these?': '"{text}" तुमच्या साठ्यात सापडले नाही. यापैकी एखादे म्हणायचे आहे का?',
}

# Short answers (facts.py)
TRANSLATIONS.update({
    "supplier": "पुरवठादार", "suppliers": "पुरवठादार", "and {n} more": "आणि आणखी {n}",
    "The supplier for {name} is {supplier}.": "{name} चा पुरवठादार {supplier} आहे.",
    "No supplier is set for {name}.": "{name} साठी पुरवठादार दिलेला नाही.",
    "Call {person} at {supplier} on {phone}.": "{supplier} मधील {person} यांना {phone} वर फोन करा.",
    "Email {person} at {supplier}: {email}": "{supplier} मधील {person} यांचा ईमेल: {email}",
    "{supplier} is in {place}.": "{supplier} चे ठिकाण: {place}.",
    "{supplier} has a reliability score of {score}.": "{supplier} चे विश्वासार्हता गुण {score} आहेत.",
    "{supplier} usually delivers in {time}.": "{supplier} ला माल द्यायला साधारण {time} लागतात.",
    "{supplier} does not supply any of your products yet.": "{supplier} सध्या तुमचे एकही उत्पादन देत नाही.",
    "{supplier} supplies {products}.": "{supplier} कडून येणारी उत्पादने: {products}.",
    "{name} takes {time} to arrive from {supplier}.": "{supplier} कडून {name} यायला {time} लागतात.",
    "{name} costs {price} per unit.": "{name} च्या एका नगाची किंमत {price} आहे.",
    "Your {units} of {name} are worth {value}.": "{name} च्या {units} ची एकूण किंमत {value} आहे.",
    "{name} is in the {category} category.": "{name} हे {category} प्रकारातील आहे.",
    "The code for {name} is {sku}.": "{name} चा कोड {sku} आहे.",
    "The reorder level for {name} is {level}. You have {units} now.": "{name} ची ऑर्डरची पातळी {level} आहे. सध्या {units} आहेत.",
    "About {n} units of {name} go out each day.": "{name} चे रोज सुमारे {n} नग जातात.",
    "This is the higher of your past daily average and the 7-day forecast.": "तुमची आधीची रोजची सरासरी आणि 7 दिवसांचा अंदाज यांपैकी जास्त असलेली संख्या घेतली आहे.",
    "{name} is out of stock.": "{name} चा साठा संपला आहे.",
    "No daily sales are recorded for {name}, so I can't tell when it will run out.": "{name} च्या रोजच्या विक्रीची नोंद नाही, त्यामुळे ते कधी संपेल हे सांगता येत नाही.",
    "{name} will run out in {time}.": "{name} चा साठा {time} पुरेल.",
    "A new order takes {time} to arrive, so order now.": "नवीन माल यायला {time} लागतात, म्हणून आत्ताच ऑर्डर करा.",
    "{stock} units ÷ about {rate} going out a day = {days} days.": "{stock} नग ÷ रोज जाणारे सुमारे {rate} नग = {days} दिवस.",
    "{name} does not need a new order right now. You have {units}.": "सध्या {name} ची ऑर्डर देण्याची गरज नाही. तुमच्याकडे {units} आहेत.",
    "You have {position} units in stock or on the way. A new order is needed at {point}.": "साठ्यात किंवा वाटेत {position} नग आहेत. {point} नग उरल्यावर नवीन ऑर्डर लागेल.",
    "Order {units} of {name} from {supplier}, about {cost}.": "{supplier} कडून {name} चे {units} ऑर्डर करा, खर्च सुमारे {cost}.",
    "Order {units} of {name}, about {cost}.": "{name} चे {units} ऑर्डर करा, खर्च सुमारे {cost}.",
    "While you wait {lead} days, about {need} units go out. Adding {safety} spare units gives a safe level of {point}.":
        "माल येईपर्यंत {lead} दिवसांत सुमारे {need} नग जातील. त्यात {safety} जास्तीचे नग धरून सुरक्षित पातळी {point} होते.",
    "{point} safe level - {position} you have or are waiting for + {batch} (one cost-efficient batch) = about {amount}.":
        "{point} सुरक्षित पातळी - {position} साठ्यात किंवा वाटेत असलेले + {batch} (एका वेळी मागवायला परवडणारे) = सुमारे {amount}.",
    "You have {units} of {name}.": "तुमच्याकडे {name} चे {units} आहेत.",
    "You have {things}.": "तुमच्याकडे {things} आहेत.",
    "You have {things}, not {claimed}.": "तुमच्याकडे {things} आहेत, {claimed} नाहीत.",
    "Yes, you have {things}.": "हो, तुमच्याकडे {things} आहेत.",
    "I can only see {account}. If you added more in another account, they are not counted here.":
        "मला फक्त {account} मधील माहिती दिसते. दुसऱ्या अकाउंटमध्ये आणखी जोडले असतील, तर ते इथे मोजलेले नाहीत.",
    "All your stock is worth {value}.": "तुमच्या सर्व साठ्याची किंमत {value} आहे.",
    "There is nothing to compare yet.": "अजून तुलना करण्यासारखे काही नाही.",
    "{name} has the highest price: {value} per unit.": "{name} सर्वात महाग आहे: एका नगाला {value}.",
    "{name} has the lowest price: {value} per unit.": "{name} सर्वात स्वस्त आहे: एका नगाला {value}.",
    "{name} has the most stock: {value}.": "{name} चा साठा सर्वात जास्त आहे: {value}.",
    "{name} has the least stock: {value}.": "{name} चा साठा सर्वात कमी आहे: {value}.",
    "{name} holds the most money: {value} of stock.": "{name} च्या साठ्याची किंमत सर्वात जास्त आहे: {value}.",
    "{name} holds the least money: {value} of stock.": "{name} च्या साठ्याची किंमत सर्वात कमी आहे: {value}.",
    "{name} will last the longest: {value}.": "{name} सर्वात जास्त काळ पुरेल: {value}.",
    "{name} will run out first: {value} left.": "{name} सर्वात आधी संपेल: {value} पुरेल.",
    "{name} sells the fastest: {value} units a day.": "{name} सर्वात जास्त विकले जाते: रोज {value} नग.",
    "{name} sells the slowest: {value} units a day.": "{name} सर्वात कमी विकले जाते: रोज {value} नग.",
    "{name} is the slowest supplier: {value} to deliver.": "{name} ला माल द्यायला सर्वात जास्त वेळ लागतो: {value}.",
    "{name} is the fastest supplier: {value} to deliver.": "{name} सर्वात लवकर माल देतात: {value}.",
    "{name} is the most reliable supplier: {value}.": "{name} सर्वात विश्वासार्ह पुरवठादार आहे: {value}.",
    "{name} is the least reliable supplier: {value}.": "{name} सर्वात कमी विश्वासार्ह पुरवठादार आहे: {value}.",
    'I can\'t find one supplier called "{name}". Your suppliers: {names}': '"{name}" नावाचा पुरवठादार सापडला नाही. तुमचे पुरवठादार: {names}',
    "I compare your live stock with expected daily sales and your supplier's delivery time. Every number is calculated from your own data.":
        "मी तुमचा सध्याचा साठा, रोजची अपेक्षित विक्री आणि पुरवठादाराला माल द्यायला लागणारा वेळ यांची तुलना करतो. प्रत्येक आकडा तुमच्याच माहितीवरून काढला जातो.",
})

# Supplier messages (supplier_message.py)
TRANSLATIONS.update({
    "This message does not change your stock plan.": "या मेसेजमुळे तुमच्या साठ्याच्या नियोजनात बदल होत नाही.",
    "Which supplier sent this?": "हा मेसेज कोणत्या पुरवठादाराने पाठवला?",
    "How many days late will it be?": "माल किती दिवस उशिरा येईल?",
    "By how many percent does the price change?": "किंमत किती टक्क्यांनी बदलेल?",
    "You do not buy any products from {supplier} yet.": "तुम्ही सध्या {supplier} कडून एकही उत्पादन घेत नाही.",
    "{supplier} will be {days} late.": "{supplier} चा माल {days} उशिरा येईल.",
    "Your stock can last until then, so you do not need to do anything.": "तोपर्यंत तुमचा साठा पुरेल, त्यामुळे काहीही करण्याची गरज नाही.",
    "{name} will run out and you would be {units} short.": "{name} चा साठा संपेल आणि {units} कमी पडतील.",
    "{n} products will run out. The biggest problem is {name}, {units} short.": "{n} उत्पादने संपतील. सर्वात मोठी अडचण {name} ची आहे, {units} कमी पडतील.",
    "The plan below cuts that to {units}.": "खालील योजनेमुळे ही कमतरता {units} इतकीच राहील.",
    "{supplier} cannot send your goods.": "{supplier} तुमचा माल पाठवू शकत नाही.",
    "Here is who can supply each product instead.": "त्याऐवजी प्रत्येक उत्पादन कोण देऊ शकेल ते खाली पाहा.",
    "No other supplier for these products is saved yet. Add one on the Suppliers page.":
        "या उत्पादनांसाठी दुसरा पुरवठादार सेव्ह केलेला नाही. Suppliers पेजवर एक जोडा.",
    "None of your products need a new supplier right now.": "सध्या कोणत्याही उत्पादनासाठी नवीन पुरवठादाराची गरज नाही.",
    "{supplier} is raising prices by {percent}%.": "{supplier} किंमत {percent}% ने वाढवत आहे.",
    "{supplier} is lowering prices by {percent}%.": "{supplier} किंमत {percent}% ने कमी करत आहे.",
    "Your next orders would cost {amount} more.": "तुमच्या पुढच्या ऑर्डरसाठी {amount} जास्त खर्च येईल.",
    "Your next orders would cost {amount} less.": "तुमच्या पुढच्या ऑर्डरसाठी {amount} कमी खर्च येईल.",
})
