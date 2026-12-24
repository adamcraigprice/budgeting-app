"""The email confirmation pages around allauth's: the "check your email" page can send the
email again, and a link that no longer confirms anything says why (already used, expired, or
not one of ours) and what to do next."""

from allauth.account import app_settings
from allauth.account.internal.flows.email_verification import send_verification_email_at_login
from allauth.account.internal.stagekit import unstash_login
from allauth.account.models import EmailAddress
from allauth.account.utils import has_verified_email
from allauth.account.views import ConfirmEmailView, EmailVerificationSentView
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.core import signing
from django.http import Http404
from django.shortcuts import redirect
from django.utils.decorators import method_decorator

SENT_AGAIN = "Sent again to {email}."
JUST_SENT = "We sent that email less than 3 minutes ago. Wait a little before asking for another."
SIGN_IN_TO_RESEND = "Sign in with your email and password, and we'll send the email again."
ALREADY_CONFIRMED = "Your email is already confirmed. Sign in to go on."


def waiting_address(login):
    """The address this browser signed up or in with, lower case: allauth keeps a new address
    that way, and an address that already has an account must not look any different."""
    if login is None:
        return ""
    return (login.email or getattr(login.user, "email", "")).lower()


@method_decorator(login_not_required, name="dispatch")
class ConfirmationSent(EmailVerificationSentView):
    """GET says which address the email went to, when this browser asked for it (allauth keeps
    the sign-up or sign-in for 15 minutes). POST sends it again, within allauth's own limit of
    one email per address every 3 minutes. A sign-up with an address that already has an account
    gets the same page and the same answers (its owner gets allauth's "you already have an
    account" email), so nothing here says whether an address is known."""

    def get_context_data(self, **kwargs):
        login = unstash_login(self.request, peek=True)
        return super().get_context_data(**kwargs) | {"sent_to": waiting_address(login)}

    def post(self, request):
        login = unstash_login(request, peek=True)
        if login is None:
            messages.info(request, SIGN_IN_TO_RESEND)
            return redirect("account_login")
        if login.user is not None and has_verified_email(login.user, login.email):
            # Confirmed meanwhile, on a phone say.
            messages.info(request, ALREADY_CONFIRMED)
            return redirect("account_login")
        if send_verification_email_at_login(request, login):
            messages.success(request, SENT_AGAIN.format(email=waiting_address(login)))
        else:
            messages.warning(request, JUST_SENT)
        return redirect("account_email_verification_sent")


def address_for(key):
    """The address a confirmation link was sent to, however old the link is, or None when we
    didn't sign it or the address is gone. The link only ever went to that address."""
    try:
        pk = signing.loads(key, salt=app_settings.SALT)
    except signing.BadSignature:
        return None
    return EmailAddress.objects.select_related("user").filter(pk=pk).first()


class ConfirmEmail(ConfirmEmailView):
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.object is None:
            address = address_for(self.kwargs["key"])
            context["already_confirmed"] = address is not None and address.verified
            context["expired"] = address is not None and not address.verified
            context["link_days"] = app_settings.EMAIL_CONFIRMATION_EXPIRE_DAYS
            context["waiting"] = address is not None and address.user.is_pending_approval
        return context

    def post(self, *args, **kwargs):
        try:
            return super().post(*args, **kwargs)
        except Http404:
            # The second press of a double press, or a page left open: the page says so.
            return self.get(*args, **kwargs)
