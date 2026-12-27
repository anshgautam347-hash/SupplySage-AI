"""Workspace ownership lookup and enforcement helpers."""
from django.db import transaction

from .models import UserProfile, Workspace


@transaction.atomic
def get_or_create_user_workspace(user) -> Workspace:
    """Return the authenticated user's isolated workspace, creating it if missing."""
    profile = UserProfile.objects.select_related("workspace").filter(user=user).first()
    if profile is not None:
        return profile.workspace

    workspace = Workspace.objects.filter(owner=user).first()
    if workspace is None:
        display_name = (user.get_full_name() or user.username).strip()
        workspace = Workspace.objects.create(
            name=f"{display_name}'s Workspace",
            owner=user,
        )
    UserProfile.objects.get_or_create(user=user, defaults={"workspace": workspace})
    return workspace


def get_user_workspace(user) -> Workspace:
    """Convenience wrapper used across views, services, and DRF APIs."""
    return get_or_create_user_workspace(user)
