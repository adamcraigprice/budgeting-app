from django import forms

from apps.core.forms import OwnedModelForm
from apps.transactions.forms import category_choices
from apps.transactions.models import CategoryKind

from .models import Budget


class BudgetForm(OwnedModelForm):
    class Meta:
        model = Budget
        fields = ["category", "amount", "period", "start_date", "end_date"]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
        }
        labels = {"amount": "Amount (CAD)", "period": "Per"}
        help_texts = {
            "category": "Spending in its subcategories counts too.",
            "end_date": "Optional. Leave empty to keep the budget going.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = category_choices(
            self.user, self.instance.category if self.instance.category_id else None
        ).filter(kind=CategoryKind.EXPENSE)
