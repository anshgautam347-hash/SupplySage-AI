from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.management import call_command
from django.db import transaction
from django.db.models import ProtectedError
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from forecasting.models import DemandRecord
from inventory.models import InventoryActivity, Product
from suppliers.models import Supplier

# Original demo names (from the seed command) -> simple names shown to judges
SIMPLE_NAMES = {
    "Industrial Optical Sensor": "Sensor",
    "Brushless Cooling Fan 120mm": "Cooling Fan",
    "Corrugated Shipping Box (L)": "Shipping Box",
    "Heavy-Duty Pallet Wrap Roll": "Pallet Wrap",
    "24V Power Supply Unit": "Power Supply",
}


def has_demo_data():
    return Product.objects.filter(is_demo=True).exists()


def ensure_demo_data():
    """Load the sample data only if it isn't already there."""
    if not has_demo_data():
        call_command("seed_data")
        for old, new in SIMPLE_NAMES.items():
            Product.objects.filter(is_demo=True, name=old).update(name=new)


def _safe_next(request):
    target = request.POST.get("next", "/")
    if url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        return target
    return "/"


@login_required
@require_POST
def load_demo_data(request):
    ensure_demo_data()
    messages.success(request, "Sample data loaded.")
    return redirect(_safe_next(request))


@login_required
@require_POST
def delete_demo_data(request):
    with transaction.atomic():
        DemandRecord.objects.filter(is_demo=True).delete()
        InventoryActivity.objects.filter(product__is_demo=True).delete()
        Product.objects.filter(is_demo=True).delete()
        try:
            Supplier.objects.filter(is_demo=True).delete()
        except ProtectedError:
            messages.warning(request, "Some demo suppliers are still used by your products, so they were kept.")
            return redirect(_safe_next(request))
    messages.success(request, "Demo data deleted.")
    return redirect(_safe_next(request))
