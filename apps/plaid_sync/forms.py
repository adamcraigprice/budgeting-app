from django import forms
from django.core.validators import RegexValidator

key_format = RegexValidator(
    r"^[A-Za-z0-9]{10,64}$", "Paste the value exactly as Plaid shows it: letters and digits only."
)


class UnechoedTextInput(forms.TextInput):
    """A text box that never renders a submitted value back into the page."""

    def format_value(self, value):
        return None


KEY_ATTRS = {"autocomplete": "off", "spellcheck": "false", "autocapitalize": "off"}


class KeysForm(forms.Form):
    """Plain form, not a ModelForm: keys are never pre-filled and never shown back, and the
    service compares the new client_id with the stored one."""

    client_id = forms.CharField(
        label="Client ID",
        max_length=64,
        validators=[key_format],
        widget=UnechoedTextInput(attrs=KEY_ATTRS),
    )
    secret = forms.CharField(
        max_length=64,
        validators=[key_format],
        widget=forms.PasswordInput(attrs={**KEY_ATTRS, "autocomplete": "new-password"}),
        help_text="Use the secret for this environment. Only its last 4 characters are shown.",
    )


class ReplaceKeysForm(KeysForm):
    disconnect = forms.BooleanField(
        required=False,
        label="Disconnect my linked institutions if this is a different client ID",
        help_text="Their access belongs to the old Plaid team, so you'd link them again.",
    )

    def __init__(self, *args, has_items=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not has_items:
            del self.fields["disconnect"]
