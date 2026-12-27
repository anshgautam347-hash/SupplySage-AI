"""Global template context for the sidebar."""
from django.db import DatabaseError
from django.db.models import F


def sidebar_alerts(request):
    """Count low-stock products scoped strictly to the authenticated user's workspace."""
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {"low_stock_count": 0, "current_workspace": None}
    try:
        from inventory.models import Product
        from workspaces.services import get_user_workspace

        workspace = get_user_workspace(request.user)
        count = Product.objects.filter(
            workspace=workspace,
            current_stock__lte=F("reorder_level"),
        ).count()
    except DatabaseError:
        count = 0
        workspace = None
    return {"low_stock_count": count, "current_workspace": workspace}
