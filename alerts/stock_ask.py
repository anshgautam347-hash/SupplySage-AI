import difflib

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.utils.html import escape

from dashboard.demo_tools import user_workspace
from inventory.models import Product
from inventory.optimization import calculate_inventory_optimization

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Ask SupplySage</title>
<style>body{font-family:Arial,sans-serif;max-width:640px;margin:40px auto;padding:0 16px}
input{width:70%;padding:10px;font-size:16px}button{padding:10px 16px;font-size:16px}
.answer{margin-top:20px;padding:16px;background:#f1f5f9;border-radius:8px;font-size:18px}</style></head>
<body><h2>Ask SupplySage</h2>
<form method="get"><input name="q" value="{q}" placeholder="when will Sensor run out?" autofocus>
<button type="submit">Ask</button></form>{answer}</body></html>"""


def _answer(products, text):
    words = text.split()
    match = None
    for product in products:
        name = product.name.lower()
        if name in text or difflib.get_close_matches(name, words, n=1, cutoff=0.75):
            match = product
            break
    if match is None:
        names = ", ".join(p.name for p in products[:10]) or "no products yet"
        return f"Ask about a product by name, for example: when will Sensor run out? Products: {names}"

    # Same demand estimate as Smart Chat, so both give the same number of days.
    opt = calculate_inventory_optimization(match)
    stock = match.current_stock
    days = opt.days_of_inventory_remaining
    if stock <= 0:
        return f"{match.name} is OUT OF STOCK. Reorder now (reorder level {match.reorder_level})."
    if days is None:
        return f"{match.name}: {stock} in stock. No daily demand recorded yet."
    return (
        f"{match.name}: {stock} in stock. At the current rate it runs out in about "
        f"{days:g} days. Reorder level is {match.reorder_level}."
    )


@login_required
def ask_stock(request):
    q = (request.GET.get("q") or "").strip()
    answer_html = ""
    if q:
        products = list(Product.objects.filter(workspace=user_workspace(request.user)))
        answer_html = f'<div class="answer">{escape(_answer(products, q.lower()))}</div>'
    return HttpResponse(PAGE.replace("{q}", escape(q)).replace("{answer}", answer_html))
