from decimal import Decimal

from django import forms
from django.db.models import Q
from django.utils import timezone

from apps.banking.models import TYPE_GROUPS, AccountGroup
from apps.core.forms import OwnedModelForm
from apps.core.validators import plausible_date
from apps.transactions.forms import category_choices
from apps.transactions.models import CategoryKind

from .models import Budget, SinkingFund

DEBT_TYPES = [t for t, group in TYPE_GROUPS.items() if group == AccountGroup.DEBT]


class BudgetForm(OwnedModelForm):
    class Meta:
        model = Budget
        fields = ["category", "amount", "period", "start_date", "end_date", "rollover_mode"]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }
        labels = {"amount": "Amount (CAD)", "period": "Per"}
        help_texts = {
            "category": "Spending in its subcategories counts too.",
            "end_date": "Optional. Leave empty to keep the budget going.",
            "rollover_mode": (
                "Carry forward adds what's left to the next period and takes an overspend off "
                "it. Set aside tallies what's left for you to move to savings yourself. Starts "
                "with the current period; changing it resets the carry."
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = category_choices(
            self.user, self.instance.category if self.instance.category_id else None
        ).filter(kind=CategoryKind.EXPENSE)
        self.fields["start_date"].validators.append(plausible_date)
        # Left out of a post (an older form), it keeps the budget's current mode.
        self.fields["rollover_mode"].required = False

    def clean_rollover_mode(self):
        return self.cleaned_data.get("rollover_mode") or self.instance.rollover_mode


DATE = forms.DateInput(attrs={"type": "date"})


class FundForm(OwnedModelForm):
    class Meta:
        model = SinkingFund
        fields = [
            "name",
            "target_amount",
            "target_date",
            "frequency",
            "start_date",
            "account",
            "starting_amount",
        ]
        widgets = {"name": forms.TextInput, "start_date": DATE, "target_date": DATE}
        help_texts = {
            "name": "For example “Japan trip”, “New laptop” or “Fall tuition”.",
            "frequency": (
                "A repeating fund starts again the day after its date, which moves on by this "
                "much. Anything saved over the target carries into the next round."
            ),
            "start_date": "The even path to the target starts here.",
            "account": (
                "Optional. Saved so far follows this account's balance (in CAD). Leave empty to "
                "keep your own tally with Add to fund and Take out."
            ),
            "starting_amount": "Only used without a linked account.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = self.instance.account_id
        accounts = self.fields["account"].queryset.exclude(type__in=DEBT_TYPES)
        self.fields["account"].queryset = accounts.filter(
            Q(archived=False) | Q(pk=current)
        ).order_by("created_at")
        self.fields["account"].empty_label = "No linked account"


class FundAdjustForm(forms.Form):
    amount = forms.DecimalField(
        label="Amount (CAD)",
        min_value=Decimal("0.01"),
        max_value=Decimal("10000000"),
        decimal_places=2,
    )
    date = forms.DateField(initial=timezone.localdate, widget=DATE)


class GoalForm(FundForm):
    """A savings goal: a fund that doesn't repeat."""

    class Meta(FundForm.Meta):
        fields = [
            "name",
            "target_amount",
            "target_date",
            "start_date",
            "account",
            "starting_amount",
        ]
        labels = {"target_date": "Target date"}
        help_texts = {
            **FundForm.Meta.help_texts,
            "name": "For example “Emergency fund”, “Car down payment” or “$10k by August”.",
            "account": (
                "Optional. Saved so far follows this account's balance (in CAD), shared with any "
                "funds and goals that link it too. Leave empty to keep your own tally with Add "
                "and Take out."
            ),
        }
