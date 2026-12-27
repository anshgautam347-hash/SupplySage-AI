from django.contrib.auth import get_user_model, login
from django.shortcuts import redirect

from dashboard.demo_tools import ensure_demo_data

DEMO_USERNAME = "demo"


def demo_login(request):
    """Sign in the shared demo account. Sample data loads into its own workspace if it is missing."""
    User = get_user_model()
    user, created = User.objects.get_or_create(
        username=DEMO_USERNAME,
        defaults={"first_name": "Demo", "email": ""},
    )
    if created:
        user.set_unusable_password()
        user.save()

    ensure_demo_data(user)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    return redirect("/")
