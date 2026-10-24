from django import forms
from django.utils import timezone

from apps.core.forms import OwnedModelForm

from .models import Account


class AccountForm(OwnedModelForm):
    class Meta:
        model = Account
        fields = [
            "name",
            "type",
            "currency",
            "institution_name",
            "last4",
            "include_in_net_worth",
            "notes",
        ]
        widgets = {
            "name": forms.TextInput,
            "last4": forms.TextInput(attrs={"inputmode": "numeric", "maxlength": 4}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }
        help_texts = {
            "last4": "Optional. Never the full account or card number.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.is_plaid:
            # Plaid reports amounts in the account's currency, so it stays as Plaid gave it.
            self.fields["currency"].disabled = True
            self.fields["currency"].help_text = "Set by Plaid."


class NewAccountForm(AccountForm):
    opening_balance = forms.DecimalField(
        max_digits=14,
        decimal_places=2,
        required=False,
        help_text="Optional. For credit cards and loans, enter the amount owed.",
    )
    balance_date = forms.DateField(
        required=False,
        initial=timezone.localdate,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text="The date of that balance. Defaults to today.",
    )


class BalanceForm(forms.Form):
    date = forms.DateField(
        initial=timezone.localdate, widget=forms.DateInput(attrs={"type": "date"})
    )
    balance = forms.DecimalField(
        max_digits=14,
        decimal_places=2,
        help_text="For credit cards and loans, enter the amount owed.",
    )


class MergeForm(forms.Form):
    target = forms.ModelChoiceField(
        queryset=Account.objects.none(),
        label="Plaid account",
        help_text="The same account, linked through Plaid.",
    )

    def __init__(self, *args, targets, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["target"].queryset = targets
