from inventory.models import Product


class ProductNotFoundError(ValueError):
    pass


class AmbiguousProductError(ValueError):
    pass


def resolve_product(text, workspace=None):
    """Find one product by SKU, then by name, strictly scoped to workspace when provided."""
    text = (text or "").strip()
    if not text:
        raise ProductNotFoundError("No product name or SKU was given.")

    qs = Product.objects.all()
    if workspace is not None:
        qs = qs.filter(workspace=workspace)

    by_sku = list(qs.filter(sku__iexact=text)[:2])
    if len(by_sku) == 1:
        return by_sku[0]

    by_name = list(qs.filter(name__icontains=text)[:6])
    if len(by_name) == 1:
        return by_name[0]
    if not by_name:
        raise ProductNotFoundError(f"No product matches '{text}' in your workspace.")

    options = ", ".join(f"{p.name} ({p.sku})" for p in by_name)
    raise AmbiguousProductError(
        f"More than one product matches '{text}': {options}. Please be more specific."
    )
