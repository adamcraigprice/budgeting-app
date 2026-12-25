from decimal import Decimal

from django import forms
from django.utils import timezone

from apps.core.forms import OwnedModelForm
from apps.core.money import Currency
from apps.core.validators import no_account_numbers, not_in_the_future, plausible_date

from .models import Account, SecurityType

PAST_DATE = [not_in_the_future, plausible_date]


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
        validators=PAST_DATE,
    )


class BalanceForm(forms.Form):
    date = forms.DateField(
        initial=timezone.localdate,
        widget=forms.DateInput(attrs={"type": "date"}),
        validators=PAST_DATE,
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


CENT = Decimal("0.01")
EIGHT_PLACES = Decimal("0.00000001")


class HoldingsDateForm(forms.Form):
    date = forms.DateField(
        label="As of",
        initial=timezone.localdate,
        widget=forms.DateInput(attrs={"type": "date"}),
        help_text="Saving replaces whatever this account held on that date.",
        validators=[plausible_date],
    )

    def clean_date(self):
        date = self.cleaned_data["date"]
        if date > timezone.localdate():
            raise forms.ValidationError("Holdings can't be dated in the future.")
        return date


class HoldingRowForm(forms.Form):
    """One hand-entered holding. Value is worked out from quantity and price when it's left
    blank; a cash row's quantity defaults to its value."""

    name = forms.CharField(max_length=200, required=False, validators=[no_account_numbers])
    ticker = forms.CharField(max_length=30, required=False, validators=[no_account_numbers])
    type = forms.ChoiceField(choices=SecurityType.choices, initial=SecurityType.ETF)
    quantity = forms.DecimalField(max_digits=24, decimal_places=8, required=False, min_value=0)
    price = forms.DecimalField(max_digits=24, decimal_places=8, required=False, min_value=0)
    value = forms.DecimalField(max_digits=14, decimal_places=2, required=False, min_value=0)
    currency = forms.ChoiceField(choices=Currency.choices)

    # Unchanged blank rows (only the defaults) are left out of the snapshot.
    def has_changed(self):
        return any(
            self.data.get(self.add_prefix(name), "").strip()
            for name in ("name", "ticker", "quantity", "price", "value")
        )

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        if not (data["name"].strip() or data["ticker"].strip()):
            raise forms.ValidationError("Give a name or a ticker.")
        quantity, price, value = data["quantity"], data["price"], data["value"]
        if value is None:
            if quantity is None or price is None:
                raise forms.ValidationError("Give the value, or the quantity and price.")
            value = (quantity * price).quantize(CENT)
        if quantity is None:
            if data["type"] != SecurityType.CASH:
                raise forms.ValidationError("Give the quantity.")
            quantity = value
        data["quantity"], data["value"] = quantity.quantize(EIGHT_PLACES), value
        if price is not None:
            data["price"] = price.quantize(EIGHT_PLACES)
        return data


class BaseHoldingRowFormSet(forms.BaseFormSet):
    """Every row may be left blank (a blanked row is removed from the snapshot). New rows start
    in the account's `currency`."""

    def __init__(self, *args, currency=Currency.CAD, **kwargs):
        self.currency = currency
        super().__init__(*args, **kwargs)

    def _construct_form(self, i, **kwargs):
        form = super()._construct_form(i, **kwargs)
        form.initial.setdefault("currency", self.currency)
        form.empty_permitted = True
        form.use_required_attribute = False
        return form

    def clean(self):
        if any(self.errors):
            return
        seen = set()
        for form in self.forms:
            data = form.cleaned_data
            if not data:
                continue
            key = data["ticker"].strip().upper() or data["name"].strip().casefold()
            if key in seen:
                raise forms.ValidationError(f"{key} is listed twice.")
            seen.add(key)

    def rows(self):
        return [form.cleaned_data for form in self.forms if form.cleaned_data]


HoldingRowFormSet = forms.formset_factory(
    HoldingRowForm, formset=BaseHoldingRowFormSet, extra=5, max_num=100, absolute_max=100
)
