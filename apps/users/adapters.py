"""allauth adapters: invite-only signup, encrypted MFA secrets, and the client IP and username
that django-axes locks out on."""

from allauth.account.adapter import DefaultAccountAdapter, get_adapter
from allauth.mfa.adapter import DefaultMFAAdapter
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction

from apps.core import crypto

from . import services

INVITE_SESSION_KEY = "invite_id"


class InviteOnlyAccountAdapter(DefaultAccountAdapter):
    def send_mail(self, template_prefix, email, context):
        # The email templates name the app and link home from these, not from the host name.
        context = {
            "app_name": settings.APP_NAME,
            "app_url": settings.APP_BASE_URL.rstrip("/"),
            **context,
        }
        super().send_mail(template_prefix, email, context)

    def is_open_for_signup(self, request):
        return services.usable_invite_by_id(request.session.get(INVITE_SESSION_KEY)) is not None

    def save_user(self, request, user, form, commit=True):
        with transaction.atomic():
            user = super().save_user(request, user, form, commit=commit)
            # Two signups racing on one invite: the loser's user is rolled back.
            if not services.redeem_invite(request.session.get(INVITE_SESSION_KEY), user):
                raise PermissionDenied("This invite has already been used or has expired.")
        request.session.pop(INVITE_SESSION_KEY, None)
        return user


class EncryptedMFAAdapter(DefaultMFAAdapter):
    """TOTP secrets and recovery-code seeds are encrypted with FIELD_ENCRYPTION_KEY."""

    def encrypt(self, text):
        return crypto.encrypt(text)

    def decrypt(self, encrypted_text):
        return crypto.decrypt(encrypted_text)


def client_ip(request):
    """Axes uses allauth's IP resolution, so both honour ALLAUTH_TRUSTED_CLIENT_IP_HEADER.
    Requests with no address at all (e.g. the test client's force_login) give None."""
    try:
        return get_adapter(request).get_client_ip(request)
    except PermissionDenied:
        return None


def lockout_username(request, credentials):
    """allauth authenticates with `email=`; the login form posts it as `login`."""
    email = (credentials or {}).get("email") or request.POST.get("login") or ""
    return email.strip().lower()
