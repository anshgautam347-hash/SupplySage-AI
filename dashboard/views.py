from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.forms import UserCreationForm
from django.shortcuts import redirect, render

from .services import get_dashboard_context


def index(request):
    """Render the main SupplySage AI executive dashboard."""
    context = get_dashboard_context()
    context["active_nav"] = "dashboard"
    return render(request, "dashboard/index.html", context)


def register_view(request):
    """Allow new analysts/operators to create an account locally."""
    if request.user.is_authenticated:
        return redirect("dashboard:index")

    if request.method == "POST":
        form = UserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            messages.success(request, f"Account '{user.username}' created and signed in.")
            return redirect("dashboard:index")
    else:
        form = UserCreationForm()

    for field in form.fields.values():
        field.widget.attrs.setdefault("class", "form-control")

    return render(request, "registration/register.html", {"form": form})
