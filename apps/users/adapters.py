"""allauth adapters: open signup with approval (invites pre-approve), no 2FA step at sign-in for
staff (they enter a code when opening the admin, see admin.py), encrypted MFA secrets, and the
client IP and username that django-axes locks out on."""

from allauth.account.adapter import DefaultAccountAdapter, get_adapter
from allauth.account.utils import has_verified_email
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.mfa.adapter import DefaultMFAAdapter
from allauth.mfa.stages import AuthenticateStage
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect
from django.urls import reverse

from apps.core import crypto

from . import services

INVITE_SESSION_KEY = "invite_id"

# allauth 65.20's stage path in DefaultAccountAdapter.get_login_stages (pinned by a test).
ALLAUTH_MFA_STAGE = "allauth.mfa.stages.AuthenticateStage"
STAFF_SKIP_MFA_STAGE = "apps.users.adapters.StaffSkipAuthenticateStage"


class StaffSkipAuthenticateStage(AuthenticateStage):
    """allauth's 2FA step at sign-in, skipped for staff: the admin and the account-security
    pages ask them for a code instead (users/mfa.py). Same stage key, so allauth's trust stage
    still finds it. A superuser who isn't staff can't open the admin and is asked as usual."""

    def _should_handle(self, request):
        user = self.login.user
        if user is not None and user.is_staff:
            return False
        return super()._should_handle(request)


class ApprovalAccountAdapter(DefaultAccountAdapter):
    def send_mail(self, template_prefix, email, context):
        # The email templates name the app and link home from these, not from the host name.
        context = {
            "app_name": settings.APP_NAME,
            "app_url": settings.APP_BASE_URL.rstrip("/"),
            **context,
        }
        super().send_mail(template_prefix, email, context)

    def is_open_for_signup(self, request):
        return True

    def save_user(self, request, user, form, commit=True):
        """An invite that redeems counts as approval in advance; any other sign-up (no invite,
        or one that expired or was used meanwhile) is saved pending and inactive."""
        with transaction.atomic():
            user = super().save_user(request, user, form, commit=False)
            user.approval = "pending"
            user.is_active = False
            if commit:
                user.save()
                invite_id = request.session.get(INVITE_SESSION_KEY)
                if invite_id and services.redeem_invite(invite_id, user):
                    user.approval = "approved"
                    user.is_active = True
                    user.save(update_fields=["approval", "is_active"])
        request.session.pop(INVITE_SESSION_KEY, None)
        return user

    def get_login_stages(self):
        return [
            STAFF_SKIP_MFA_STAGE if stage == ALLAUTH_MFA_STAGE else stage
            for stage in super().get_login_stages()
        ]

    def pre_login(self, request, user, **kwargs):
        # A pending account whose address isn't confirmed yet goes on to allauth's
        # verification stage (which sends the email); a confirmed one waits for approval.
        if user.is_pending_approval:
            if has_verified_email(user, kwargs.get("email")):
                return redirect("signup_pending")
            return None
        return super().pre_login(request, user, **kwargs)

    def get_password_change_redirect_url(self, request):
        # Not the empty form again (allauth's default), which reads as "it didn't work".
        return reverse("settings")

    def get_email_verification_redirect_url(self, email_address):
        # The link was opened in another browser than the sign-up (an email app's own, say):
        # the waiting page, not a sign-in form that could only lead there.
        if email_address.user.is_pending_approval:
            return reverse("signup_pending")
        return super().get_email_verification_redirect_url(email_address)

    def login(self, request, user):
        # The one place a session is started: never for a pending or inactive account,
        # including the login allauth resumes after a pending account confirms its email.
        # Pending first: an account ticked active by hand is still not approved.
        if user.is_pending_approval:
            raise ImmediateHttpResponse(redirect("signup_pending"))
        if not user.is_active:
            raise ImmediateHttpResponse(self.respond_user_inactive(request, user))
        super().login(request, user)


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
