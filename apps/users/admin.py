"""The admin holds users and invites only. Financial models are never registered, and the apps
that register their own models (auth groups, allauth, axes) are unregistered here."""

from allauth.account.decorators import secure_admin_login
from django.conf import settings
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.core.exceptions import PermissionDenied
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.cache import add_never_cache_headers

from . import services
from .models import Invite, User

MAX_INVITE_DAYS = 30

# Admin sign-in goes through allauth, so 2FA and lockouts apply there too.
admin.site.login = secure_admin_login(admin.site.login)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ["email"]
    list_display = ["email", "approval", "is_active", "is_staff", "date_joined", "last_login"]
    list_filter = ["approval", "is_active", "is_staff", "is_superuser"]
    search_fields = ["email"]
    # Approval is decided from the email link (users.services), not edited here.
    readonly_fields = [
        "date_joined",
        "last_login",
        "approval",
        "approval_decided_at",
        "approval_decided_by",
    ]
    fieldsets = [
        (None, {"fields": ["email", "password"]}),
        ("Permissions", {"fields": ["is_active", "is_staff", "is_superuser", "user_permissions"]}),
        ("Approval", {"fields": ["approval", "approval_decided_at", "approval_decided_by"]}),
        ("Dates", {"fields": ["date_joined", "last_login"]}),
    ]
    add_fieldsets = [(None, {"classes": ["wide"], "fields": ["email", "password1", "password2"]})]
    filter_horizontal = ["user_permissions"]


@admin.register(Invite)
class InviteAdmin(admin.ModelAdmin):
    """Read-only list. "Add invite" makes a one-time link and shows it once on that page (only the
    code's hash is stored); `manage.py create_invite` does the same from a shell."""

    list_display = ["id", "created_by", "created_at", "expires_at", "used_by", "used_at"]
    readonly_fields = list_display

    def has_add_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return False

    def add_view(self, request, form_url="", extra_context=None):
        if not self.has_add_permission(request):
            raise PermissionDenied
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": "Add invite",
            "days": services.DEFAULT_INVITE_DAYS,
            "max_days": MAX_INVITE_DAYS,
            "link": None,
        }
        if request.method == "POST":
            try:
                days = int(request.POST.get("days", ""))
            except ValueError:
                days = 0
            if 1 <= days <= MAX_INVITE_DAYS:
                invite, code = services.create_invite(created_by=request.user, days=days)
                path = reverse("accept_invite", args=[code])
                context.update(
                    link=settings.APP_BASE_URL.rstrip("/") + path,
                    expires_at=invite.expires_at,
                    days=days,
                )
            else:
                context.update(days=request.POST.get("days", ""), error=True)
        response = TemplateResponse(request, "admin/users/invite/add_invite.html", context)
        add_never_cache_headers(response)  # the page may show a live link
        return response


# Everything other apps registered before this module ran (apps.users is last in INSTALLED_APPS).
for _model in [m for m in admin.site._registry if m not in (User, Invite)]:
    admin.site.unregister(_model)
