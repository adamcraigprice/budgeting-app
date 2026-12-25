from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.utils import timezone

from apps.banking.cash import NEW_CASH
from apps.banking.forms import AccountForm, BalanceForm, NewAccountForm
from apps.banking.models import INVESTMENT_GROUPS, TYPE_GROUPS, Account
from apps.banking.models import Source as AccountSource
from apps.budgets.models import Budget, SinkingFund
from apps.core import dates
from apps.core.forms import OwnedModelForm
from apps.plaid_sync.forms import KEY_ATTRS
from apps.planning.forms import (
    DATE,
    ContributionRoomForm,
    FhsaSettingsForm,
    TermForm,
    TermTemplateForm,
)
from apps.planning.models import Basis
from apps.planning.schedule import Frequency
from apps.transactions.forms import ONE_OFF_HELP, CategoryForm, LabelForm, category_choices
from apps.transactions.models import Category, CategoryKind, OneOff

from . import routing
from .models import Provider

key_characters = RegexValidator(
    r"^[A-Za-z0-9_\-]+$",
    "Paste the key exactly as the provider shows it: letters, digits, dashes and underscores.",
)
KEY_MIN_LENGTH = 20
account_id_format = RegexValidator(
    r"^[0-9a-fA-F]{32}$", "A Cloudflare account ID is 32 letters and digits (0-9, a-f)."
)


def key_format(value):
    """What's wrong is said as it is: a character no key has, or a key cut short (the field is
    emptied after an error, so the person can't see which)."""
    key_characters(value)
    if len(value) < KEY_MIN_LENGTH:
        raise ValidationError("That looks too short. Copy the whole key and paste it again.")


class KeyForm(forms.Form):
    """Plain form: a key is never pre-filled and never shown back, not even after an error."""

    api_key = forms.CharField(
        label="API key",
        max_length=200,
        validators=[key_format],
        widget=forms.PasswordInput(attrs={**KEY_ATTRS, "autocomplete": "new-password"}),
        help_text="Only its last 4 characters are shown after it's saved.",
    )
    account_id = forms.CharField(
        label="Account ID",
        max_length=32,
        validators=[account_id_format],
        widget=forms.PasswordInput(attrs={**KEY_ATTRS, "autocomplete": "off"}),
        help_text="On the Workers AI page of your Cloudflare dashboard, under Use REST API.",
    )

    def __init__(self, *args, provider, **kwargs):
        super().__init__(*args, **kwargs)
        if provider == Provider.CLOUDFLARE:
            self.fields["api_key"].label = "API token"
        else:
            del self.fields["account_id"]


# How each provider reads in the Connect your AI dropdown.
PROVIDER_NOTES = {
    Provider.GROQ: "free, recommended",
    Provider.CLOUDFLARE: "free",
    Provider.ANTHROPIC: "paid",
    Provider.OPENCODE_GO: "subscription",
}


def provider_choice_label(provider):
    return f"{Provider(provider).label} ({PROVIDER_NOTES[provider]})"


class ConnectForm(forms.Form):
    """Connect your AI: one dropdown of the providers the user has no key for yet, then that
    provider's key (and Cloudflare's account ID). Like KeyForm, nothing is pre-filled or shown
    back."""

    provider = forms.ChoiceField(label="AI provider")
    api_key = forms.CharField(
        label="API key",
        max_length=200,
        validators=[key_format],
        widget=forms.PasswordInput(attrs={**KEY_ATTRS, "autocomplete": "new-password"}),
        help_text="Only its last 4 characters are shown after it's saved.",
    )
    account_id = forms.CharField(
        label="Cloudflare account ID",
        max_length=32,
        required=False,
        validators=[account_id_format],
        widget=forms.PasswordInput(attrs={**KEY_ATTRS, "autocomplete": "off"}),
        help_text="Cloudflare only: on the Workers AI page of your Cloudflare dashboard, under "
        "Use REST API.",
    )

    def __init__(self, *args, available, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["provider"].choices = [(p, provider_choice_label(p)) for p in available]

    def clean(self):
        cleaned = super().clean()
        provider = cleaned.get("provider")
        if provider == Provider.CLOUDFLARE:
            if not cleaned.get("account_id") and "account_id" not in self.errors:
                self.add_error("account_id", "Cloudflare needs your account ID.")
        else:
            # The field only shows for Cloudflare; anything typed for another provider is
            # dropped rather than saved.
            cleaned["account_id"] = ""
            self.errors.pop("account_id", None)
        return cleaned


def model_choice_label(model, best):
    if best:
        return f"{model.label} (best)"
    return f"{model.label} (lighter, faster)" if model.size == routing.SMALL else model.label


class TaskModelsForm(forms.Form):
    """The Advanced page: a model per task, from the keys the user holds. Blank is Automatic,
    the best model of the key in use, and the option names it (`automatic`: {task key:
    (provider, model id)})."""

    def __init__(self, *args, connected, automatic, **kwargs):
        super().__init__(*args, **kwargs)
        groups = []
        for provider, offered in connected.items():
            models = routing.usable_models(provider, offered)
            groups.append(
                (
                    Provider(provider).label,
                    [
                        (
                            routing.choice_value(provider, m.id),
                            model_choice_label(m, m is models[0]),
                        )
                        for m in models
                    ],
                )
            )
        for task in routing.PICKABLE:
            provider, model_id = automatic[task.key]
            label = f"{routing.model_label(provider, model_id)}, {Provider(provider).label}"
            self.fields[f"task_{task.key}"] = forms.ChoiceField(
                label=task.label,
                required=False,
                choices=[("", f"Automatic ({label})"), *groups],
                help_text=task.hint,
            )

    def task_models(self):
        return {
            task.key: self.cleaned_data.get(f"task_{task.key}", "") for task in routing.PICKABLE
        }


class TokenCapForm(forms.Form):
    monthly_token_cap = forms.IntegerField(
        label="Monthly token limit",
        min_value=routing.MIN_MONTHLY_TOKEN_CAP,
        max_value=routing.MAX_MONTHLY_TOKEN_CAP,
        help_text="Tokens sent and received per calendar month, across every AI feature. "
        "When it's reached, AI waits until next month or until you raise it.",
    )


class BudgetProposalForm(OwnedModelForm):
    """Tweaking a proposed budget: its amount, period and start (the category is what the
    proposal is about, so it stays)."""

    class Meta:
        model = Budget
        fields = ["amount", "period", "start_date"]
        widgets = {"start_date": forms.DateInput(attrs={"type": "date"})}
        labels = {"amount": "Amount (CAD)", "period": "Per"}


class GoalChangeForm(OwnedModelForm):
    """Tweaking a proposed change to a goal: its new target and date (the goal stays)."""

    class Meta:
        model = SinkingFund
        fields = ["target_amount", "target_date"]
        widgets = {"target_date": forms.DateInput(attrs={"type": "date"})}
        labels = {"target_date": "Target date"}


# --- Tweaking proposals whose values aren't one model form's fields ---


class ProposalForm(forms.Form):
    """A plain form for tweaking a proposal: `model_data` hands its cleaned values back to
    `proposals.tweak` (empty ones as None)."""

    def __init__(self, data=None, *, user=None, **kwargs):
        super().__init__(data, **kwargs)
        self.user = user

    def model_data(self):
        return {name: (value if value != "" else None) for name, value in self.cleaned_data.items()}


MONEY = {"min_value": 0, "max_value": 10_000_000, "decimal_places": 2}


class PlanItemChangeForm(ProposalForm):
    """Tweaking a proposed change to an income or recurring expense (the item stays)."""

    amount = forms.DecimalField(label="New amount each payment (CAD)", required=False, **MONEY)
    frequency = forms.ChoiceField(
        label="Paid", required=False, choices=[("", "No change"), *Frequency.choices]
    )
    basis = forms.ChoiceField(
        label="Amount is", required=False, choices=[("", "No change"), *Basis.choices]
    )
    category = forms.ModelChoiceField(queryset=None, required=False, empty_label="No change")
    start_date = forms.DateField(label="New first payment", required=False, widget=DATE)
    from_date = forms.DateField(
        label="Change from",
        required=False,
        widget=DATE,
        help_text="Optional. It ends the day before and goes on with the change from then.",
    )

    def __init__(self, *args, income, **kwargs):
        super().__init__(*args, **kwargs)
        if income:
            del self.fields["category"]
        else:
            del self.fields["basis"]
            self.fields["category"].queryset = category_choices(self.user, None).filter(
                kind=CategoryKind.EXPENSE
            )


class EndDateForm(ProposalForm):
    end_date = forms.DateField(label="Last day", widget=DATE)


class DetectedChargeForm(ProposalForm):
    is_subscription = forms.BooleanField(label="Subscription", required=False)


class OwnTransfersForm(ProposalForm):
    """Tweaking proposed transfers between the user's own accounts: untick the ones that
    aren't."""

    transfers = forms.MultipleChoiceField(
        label="Transfers",
        widget=forms.CheckboxSelectMultiple,
        error_messages={"required": "Keep at least one, or reject the proposal."},
    )

    def __init__(self, *args, pairs, **kwargs):
        super().__init__(*args, **kwargs)
        self.pairs = {pair.key: pair for pair in pairs}
        field = self.fields["transfers"]
        field.choices = [
            (
                key,
                f"{dates.month_day(pair.out.date)} · {pair.amount:,} {pair.into.currency} · "
                f"{pair.out.account} → {pair.into.account}",
            )
            for key, pair in self.pairs.items()
        ]
        field.initial = list(self.pairs)

    def model_data(self):
        kept = [self.pairs[key] for key in self.cleaned_data["transfers"]]
        return {"transactions": [row for pair in kept for row in (pair.out, pair.into)]}


class TermModeForm(ProposalForm):
    on = forms.BooleanField(label="Term mode on", required=False)


class TermTemplateProposalForm(TermTemplateForm):
    """Tweaking a proposed term: the template's own form (its kind stays)."""

    def model_data(self):
        return {name: (value if value != "" else None) for name, value in self.cleaned_data.items()}


class FhsaProposalForm(FhsaSettingsForm):
    def model_data(self):
        return dict(self.cleaned_data)


class TermChangeForm(TermForm):
    """Tweaking a proposed change to a term: its name and dates (its kind stays)."""

    class Meta(TermForm.Meta):
        fields = ["name", "start_date", "end_date"]


class RoomProposalForm(ContributionRoomForm):
    """Tweaking proposed contribution room: the type, year and room (never the note)."""

    class Meta(ContributionRoomForm.Meta):
        fields = ["kind", "year", "room"]


# --- Accounts, categories and transactions ---


class AccountProposalForm(NewAccountForm):
    """Tweaking a proposed manual account: its name, type, currency and opening balance."""

    class Meta(NewAccountForm.Meta):
        fields = ["name", "type", "currency"]

    def model_data(self):
        return {
            **super().model_data(),
            "opening_balance": self.cleaned_data.get("opening_balance"),
            "balance_date": self.cleaned_data.get("balance_date"),
        }


class AccountChangeForm(AccountForm):
    """Tweaking a proposed change to an account: its name, type and net worth choice."""

    class Meta(AccountForm.Meta):
        fields = ["name", "type", "include_in_net_worth"]


def _manual_accounts(user):
    return Account.objects.for_user(user).filter(source=AccountSource.MANUAL, archived=False)


class AccountPickForm(ProposalForm):
    """Tweaking which account a proposal archives."""

    account = forms.ModelChoiceField(queryset=Account.objects.none(), empty_label=None)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = _manual_accounts(self.user).order_by("created_at")


class BalanceProposalForm(BalanceForm):
    """Tweaking a proposed balance: the amount and its date (the account stays)."""

    def __init__(self, data=None, *, user=None, **kwargs):
        super().__init__(data, **kwargs)
        self.user = user

    def model_data(self):
        return dict(self.cleaned_data)


class CategoryProposalForm(CategoryForm):
    """Tweaking a proposed category: its name, kind and parent."""

    class Meta(CategoryForm.Meta):
        fields = ["name", "kind", "parent"]


class CategoryRenameForm(OwnedModelForm):
    class Meta(CategoryForm.Meta):
        fields = ["name"]


class CategoryPickForm(ProposalForm):
    """Tweaking which category a proposal archives."""

    category = forms.ModelChoiceField(queryset=Category.objects.none(), empty_label=None)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = (
            Category.objects.for_user(self.user).filter(archived=False).order_by("name")
        )


class TransactionProposalForm(ProposalForm):
    """Tweaking a proposed transaction: everything about it (accounts kept by hand only)."""

    merchant = forms.CharField(max_length=80)
    direction = forms.ChoiceField(
        choices=[("spent", "Spent (money out)"), ("received", "Received (money in)")],
        widget=forms.RadioSelect,
    )
    amount = forms.DecimalField(**(MONEY | {"min_value": Decimal("0.01")}))
    date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    category = forms.ModelChoiceField(
        queryset=Category.objects.none(), required=False, empty_label="Uncategorized"
    )
    account = forms.ModelChoiceField(queryset=Account.objects.none(), empty_label=None)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = category_choices(self.user)
        investments = [each for each, group in TYPE_GROUPS.items() if group in INVESTMENT_GROUPS]
        self.fields["account"].queryset = _manual_accounts(self.user).exclude(type__in=investments)
        if self.initial["account"] is None or self.initial["cash"]:  # a Cash account can come too
            self.fields["account"].required = False
            self.fields["account"].empty_label = NEW_CASH

    def clean_date(self):
        day = self.cleaned_data["date"]
        if day > timezone.localdate():
            raise forms.ValidationError("That day hasn't happened yet.")
        return day


class RecategorizeProposalForm(ProposalForm):
    """Tweaking proposed recategorizing: the category and whether the same merchants' other
    transactions move too (the transactions stay)."""

    category = forms.ModelChoiceField(queryset=Category.objects.none(), empty_label=None)
    include_similar = forms.BooleanField(
        label="Also the same merchants' other transactions", required=False
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = category_choices(self.user)


class OneOffProposalForm(ProposalForm):
    """Tweaking a proposed one-off choice: always, never or automatic (the transactions stay)."""

    one_off = forms.ChoiceField(
        choices=OneOff.choices, widget=forms.RadioSelect, label="One-off", help_text=ONE_OFF_HELP
    )


class LabelProposalForm(LabelForm):
    """Tweaking a proposed e-transfer label (the person stays)."""

    def __init__(self, data=None, *, user=None, **kwargs):
        super().__init__(data, **kwargs)
        self.user = user

    def model_data(self):
        return dict(self.cleaned_data)
