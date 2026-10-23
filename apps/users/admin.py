"""The admin holds users and invites only. Financial models are never registered, and the apps
that register their own models (auth groups, allauth, axes) are unregistered here."""

from allauth.account.decorators import secure_admin_login
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import Invite, User

# Admin sign-in goes through allauth, so 2FA and lockouts apply there too.
admin.site.login = secure_admin_login(admin.site.login)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ["email"]
    list_display = ["email", "is_active", "is_staff", "date_joined", "last_login"]
    list_filter = ["is_active", "is_staff", "is_superuser"]
    search_fields = ["email"]
    readonly_fields = ["date_joined", "last_login"]
    fieldsets = [
        (None, {"fields": ["email", "password"]}),
        ("Permissions", {"fields": ["is_active", "is_staff", "is_superuser", "user_permissions"]}),
        ("Dates", {"fields": ["date_joined", "last_login"]}),
    ]
    add_fieldsets = [(None, {"classes": ["wide"], "fields": ["email", "password1", "password2"]})]
    filter_horizontal = ["user_permissions"]


@admin.register(Invite)
class InviteAdmin(admin.ModelAdmin):
    """Read-only list; invites are created by `manage.py create_invite`, which shows the code."""

    list_display = ["id", "created_by", "created_at", "expires_at", "used_by", "used_at"]
    readonly_fields = list_display

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


# Everything other apps registered before this module ran (apps.users is last in INSTALLED_APPS).
for _model in [m for m in admin.site._registry if m not in (User, Invite)]:
    admin.site.unregister(_model)
