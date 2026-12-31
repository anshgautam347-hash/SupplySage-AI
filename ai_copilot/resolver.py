"""Find the product a person means, even when it was spoken, misspelled or half remembered."""
import difflib
import re

from ai_copilot.language import plain_form, sound, to_latin, tr
from inventory.models import Product

SPOKEN_DIGITS = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}


class ProductNotFoundError(ValueError):
    """asked is the name that was not found; options are products to offer instead."""

    def __init__(self, message, asked="", options=()):
        super().__init__(message)
        self.asked, self.options = asked, list(options)


class AmbiguousProductError(ProductNotFoundError):
    pass


def _key(text):
    """'Elec 103', 'elec-103' and 'elec one zero three' all become 'elec103'."""
    words = re.findall(r"[^\W_]+", to_latin(text or "").lower())
    return "".join(SPOKEN_DIGITS.get(word, word) for word in words)


def _split(key):
    return re.sub(r"\d", "", key), re.sub(r"\D", "", key)


def _alike(first, second):
    return difflib.SequenceMatcher(None, first, second).ratio()


def _candidates(products, text):
    """Best matches, most certain rule first. More than one result means it is unclear."""
    wanted = _key(text)
    if not wanted:
        return []
    keys = [(product, _key(product.name), _key(product.sku)) for product in products]

    rules = (
        lambda name, sku: wanted in (name, sku),
        lambda name, sku: wanted.rstrip("s") == name.rstrip("s"),
        lambda name, sku: len(sku) >= 3 and sku in wanted,    # "Cooling Fan (ELEC-103)"
        lambda name, sku: len(name) >= 4 and name in wanted,  # "my sensor units"
        lambda name, sku: len(wanted) >= 3 and wanted in name,
    )
    for rule in rules:
        found = [product for product, name, sku in keys if rule(name, sku)]
        if found:
            return found

    letters, digits = _split(wanted)
    if digits:  # "alec 103" or just "103"
        found = [product for product, _, sku in keys if _split(sku)[1] == digits
                 and (not letters or _alike(letters, _split(sku)[0]) >= 0.5)]
        if found:
            return found

    scored = sorted(((_alike(wanted, name), index) for index, (_, name, _) in enumerate(keys)), reverse=True)
    if scored and scored[0][0] >= 0.75:
        best = scored[0][0]
        return [keys[index][0] for score, index in scored if best - score < 0.05]

    heard = sorted(((_alike(sound(text), sound(product.name)), index)
                    for index, product in enumerate(products)), reverse=True)
    if heard and heard[0][0] >= 0.8:  # "कूलिंग फॅन" for Cooling Fan
        return [products[index] for score, index in heard if heard[0][0] - score < 0.05]
    return []


def resolve_product(text, workspace=None):
    """Return one product from this workspace, or explain kindly why it is unclear."""
    text = (text or "").strip()
    products = Product.objects.all()
    if workspace is not None:
        products = products.filter(workspace=workspace)
    products = list(products.select_related("supplier"))

    if not products:
        raise ProductNotFoundError(
            tr("You don't have any products yet. Add one on the Inventory page, then ask me again."), text)
    if not text:
        raise ProductNotFoundError(tr("Which product do you mean?"), "", products[:4])

    found = _candidates(products, text) or _candidates(products, plain_form(text))
    if len(found) == 1:
        return found[0]
    if found:
        names = ", ".join(f"{p.name} ({p.sku})" for p in found[:4])
        raise AmbiguousProductError(
            tr('I found more than one match for "{text}": {names}. Which one do you mean?', text=text, names=names),
            text, found[:4])

    wanted = _key(text)
    nearest = sorted(products, key=lambda p: -max(_alike(wanted, _key(p.name)), _alike(wanted, _key(p.sku))))[:4]
    raise ProductNotFoundError(
        tr('I couldn\'t find "{text}" in your inventory. Did you mean one of these?', text=text), text, nearest)
