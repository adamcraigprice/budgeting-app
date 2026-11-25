"""Step-up 2FA. Staff sign in with a password alone (adapters.StaffSkipAuthenticateStage), so a
code entered this session is what guards the admin (admin.py) and the pages that could take over
an account: recovery codes, turning 2FA off or on, the email address and the password. allauth's
own reauthentication would accept a password re-entry there, which a stolen password passes."""

from urllib.parse import urlencode

from allauth.mfa.models import Authenticator
from allauth.mfa.utils import is_mfa_enabled
from django.shortcuts import redirect
from django.urls import reverse

# allauth 65.20's method name for a 2FA code in the session's authentication records (pinned by
# a test, with the session key).
MFA_METHOD = "mfa"

# allauth pages that need a code this session from anyone with 2FA on. Everyone else with 2FA
# on entered one at sign-in, so only staff are ever asked here.
STEP_UP_URL_NAMES = frozenset(
    {
        "mfa_view_recovery_codes",
        "mfa_generate_recovery_codes",
        "mfa_download_recovery_codes",
        "mfa_activate_totp",
        "mfa_deactivate_totp",
        "account_email",
        "account_change_password",
        "account_set_password",
    }
)


def entered_mfa_code(request):
    """Whether this session holds a code entered with one of request.user's own authenticators
    (a record left by anyone else, or by a deleted authenticator, doesn't count)."""
    # Imported here: allauth.account.authentication at module load is a circular import.
    from allauth.account.authentication import get_authentication_records

    ids = {
        r.get("id") for r in get_authentication_records(request) if r.get("method") == MFA_METHOD
    }
    ids.discard(None)
    return bool(ids) and Authenticator.objects.filter(user=request.user, pk__in=ids).exists()


def ask_for_code(request):
    """A redirect to allauth's code page, back to this page afterwards."""
    query = urlencode({"next": request.get_full_path()})
    return redirect(f"{reverse('mfa_reauthenticate')}?{query}")


class StepUpMiddleware:
    """Sends a user with 2FA on to the code page before a STEP_UP_URL_NAMES page, unless they
    entered a code this session."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        match = request.resolver_match
        if match is None or match.url_name not in STEP_UP_URL_NAMES:
            return None
        user = request.user
        if not user.is_authenticated or not is_mfa_enabled(user):
            return None
        if entered_mfa_code(request):
            return None
        return ask_for_code(request)
