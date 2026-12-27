from django.contrib import admin

from .models import UserProfile, Workspace


@admin.register(Workspace)
class WorkspaceAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "company_name", "currency", "created_at")
    search_fields = ("name", "owner__username", "company_name")


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "workspace", "job_title", "phone")
    search_fields = ("user__username", "workspace__name")
