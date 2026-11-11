"""Re-authentication for deleting an account: the password, plus a 2FA code when 2FA is on."""

from allauth.core import ratelimit
from allauth.mfa.adapter import get_adapter as get_mfa_adapter
from allauth.mfa.base.forms import ReauthenticateForm as MFACodeForm
from django import forms

from . import deletion

# The limit itself is ACCOUNT_RATE_LIMITS["delete_account"] in settings.
RATE_LIMIT_ACTION = "delete_account"
TOO_MANY = "Too many tries. Wait 15 minutes, then try again."
WRONG_PASSWORD = "That isn't your password."
WRONG_CODE = "That code isn't right. Use a fresh code from your authenticator app."


class DeleteAccountForm(forms.Form):
    """Proves it's really the account's owner asking. Every submit counts toward the limit, so
    a borrowed session can't guess the password. The code is only checked once the password
    is right: a wrong password never burns a recovery code."""

    password = forms.CharField(
        label="Your password",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
    code = forms.CharField(
        label="Authenticator code",
        help_text="The 6-digit code from your authenticator app, or a recovery code.",
        max_length=32,
        widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric"}),
    )

    def __init__(self, *args, request, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request
        self.user = request.user
        self.needs_code = get_mfa_adapter().is_mfa_enabled(self.user)
        if not self.needs_code:
            del self.fields["code"]

    def clean(self):
        cleaned = super().clean()
        if self.errors:
            return cleaned
        if not ratelimit.consume(self.request, action=RATE_LIMIT_ACTION, user=self.user):
            raise forms.ValidationError(TOO_MANY)
        if not self.user.check_password(cleaned["password"]):
            self.add_error("password", WRONG_PASSWORD)
            return cleaned
        if self.needs_code:
            # Before the code: a 2FA code (a recovery code above all) is only spent once the
            # delete can go ahead.
            deletion.check_plaid_reachable(self.user)
            code_form = MFACodeForm(data={"code": cleaned["code"].strip()}, user=self.user)
            if not code_form.is_valid():
                self.add_error("code", WRONG_CODE)
        return cleaned
