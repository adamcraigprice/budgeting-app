from django import forms

from apps.core.forms import OwnedModelForm
from apps.transactions.forms import category_choices
from apps.transactions.models import CategoryKind

from .models import Budget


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
        # Left out of a post (an older form), it keeps the budget's current mode.
        self.fields["rollover_mode"].required = False

    def clean_rollover_mode(self):
        return self.cleaned_data.get("rollover_mode") or self.instance.rollover_mode
