from django.contrib.auth import get_user_model, login
from django.core.management import call_command
from django.shortcuts import redirect

from inventory.models import Product
from workspaces.models import UserProfile

DEMO_USERNAME = "demo"


def _demo_workspace():
    """Return the workspace that already owns sample products, if any."""
    product = Product.objects.exclude(workspace=None).select_related("workspace").first()
    return product.workspace if product else None


def demo_login(request):
    """Sign in the shared demo account and point it at the sample-data workspace."""
    User = get_user_model()
    user, created = User.objects.get_or_create(
        username=DEMO_USERNAME,
        defaults={"first_name": "Demo", "email": ""},
    )
    if created:
        user.set_unusable_password()
        user.save()

    workspace = _demo_workspace()
    if workspace is None:
        call_command("seed_data")
        call_command("rename_demo_products")
        workspace = _demo_workspace()

    if workspace is not None:
        profile, _ = UserProfile.objects.get_or_create(user=user, defaults={"workspace": workspace})
        if profile.workspace_id != workspace.id:
            profile.workspace = workspace
            profile.save()

    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return redirect("/")
