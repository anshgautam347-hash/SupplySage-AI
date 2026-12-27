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
from workspaces.models import UserProfile, Workspace

# Original demo names (from the seed command) -> simple names shown to judges
SIMPLE_NAMES = {
    "Industrial Optical Sensor": "Sensor",
    "Brushless Cooling Fan 120mm": "Cooling Fan",
    "Corrugated Shipping Box (L)": "Shipping Box",
    "Heavy-Duty Pallet Wrap Roll": "Pallet Wrap",
    "24V Power Supply Unit": "Power Supply",
}


def user_workspace(user):
    """The workspace this user works in. Creates one if the account doesn't have one yet."""
    profile = UserProfile.objects.filter(user=user).select_related("workspace").first()
    if profile is not None and profile.workspace_id:
        return profile.workspace
    workspace = Workspace.objects.filter(owner=user).first()
    if workspace is None:
        workspace = Workspace.objects.create(owner=user, name=f"{user.username} workspace")
    if profile is None:
        UserProfile.objects.create(user=user, workspace=workspace)
    else:
        profile.workspace = workspace
        profile.save()
    return workspace


def has_demo_data(workspace):
    return Product.objects.filter(is_demo=True, workspace=workspace).exists()


def _delete_demo_records(workspace, request=None):
    """Remove only this workspace's demo records. Returns False if some demo suppliers were kept."""
    with transaction.atomic():
        DemandRecord.objects.filter(is_demo=True, product__workspace=workspace).delete()
        InventoryActivity.objects.filter(product__is_demo=True, product__workspace=workspace).delete()
        Product.objects.filter(is_demo=True, workspace=workspace).delete()
        try:
            Supplier.objects.filter(is_demo=True, workspace=workspace).delete()
        except ProtectedError:
            if request is not None:
                messages.warning(request, "Some demo suppliers are still used by your products, so they were kept.")
            return False
    return True


def _load_demo_records(workspace):
    call_command("seed_data", workspace_id=workspace.pk)
    for old, new in SIMPLE_NAMES.items():
        Product.objects.filter(is_demo=True, workspace=workspace, name=old).update(name=new)


def ensure_demo_data(user):
    """Load the sample data into the user's workspace only if it isn't already there (used by Try Demo)."""
    workspace = user_workspace(user)
    if not has_demo_data(workspace):
        _load_demo_records(workspace)


def _safe_next(request):
    target = request.POST.get("next", "/")
    if url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        return target
    return "/"


@login_required
@require_POST
def load_demo_data(request):
    """Always start fresh in the user's workspace: remove old demo records, then load the sample set again."""
    workspace = user_workspace(request.user)
    if _delete_demo_records(workspace, request):
        _load_demo_records(workspace)
        messages.success(request, "Sample data loaded.")
    return redirect(_safe_next(request))


@login_required
@require_POST
def delete_demo_data(request):
    workspace = user_workspace(request.user)
    if _delete_demo_records(workspace, request):
        messages.success(request, "Demo data deleted.")
    return redirect(_safe_next(request))
