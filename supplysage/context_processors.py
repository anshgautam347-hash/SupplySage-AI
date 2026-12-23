"""Global template context for the sidebar."""
from django.db import DatabaseError
from django.db.models import F


def sidebar_alerts(request):
    """Count products at or below their reorder level for the sidebar badge."""
    try:
        from inventory.models import Product

        count = Product.objects.filter(current_stock__lte=F("reorder_level")).count()
    except DatabaseError:
        count = 0
    return {"low_stock_count": count}
