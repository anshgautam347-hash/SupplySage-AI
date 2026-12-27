from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from .models import UserProfile
from .services import get_user_workspace


@login_required
def profile_settings(request):
    """Manage user profile and workspace configuration."""
    workspace = get_user_workspace(request.user)
    profile, _ = UserProfile.objects.get_or_create(user=request.user, defaults={"workspace": workspace})

    if request.method == "POST":
        request.user.first_name = request.POST.get("first_name", "").strip()
        request.user.last_name = request.POST.get("last_name", "").strip()
        request.user.email = request.POST.get("email", "").strip()
        request.user.save(update_fields=["first_name", "last_name", "email"])

        profile.job_title = request.POST.get("job_title", "").strip()
        profile.phone = request.POST.get("phone", "").strip()
        profile.save(update_fields=["job_title", "phone", "updated_at"])

        ws_name = request.POST.get("workspace_name", "").strip()
        if ws_name:
            workspace.name = ws_name
        workspace.company_name = request.POST.get("company_name", "").strip()
        currency = request.POST.get("currency", "USD").strip().upper()[:8] or "USD"
        workspace.currency = currency
        workspace.save(update_fields=["name", "company_name", "currency", "updated_at"])

        messages.success(request, "Profile and workspace settings saved.")
        return redirect("workspaces:profile")

    return render(
        request,
        "workspaces/profile.html",
        {
            "profile": profile,
            "workspace": workspace,
            "active_nav": "profile",
        },
    )
