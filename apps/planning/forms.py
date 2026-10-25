from django import forms

from apps.core.forms import OwnedModelForm
from apps.transactions.forms import category_choices
from apps.transactions.models import CategoryKind

from .models import IncomePeriod, RecurringExpense

DATE = forms.DateInput(attrs={"type": "date"})


class IncomePeriodForm(OwnedModelForm):
    class Meta:
        model = IncomePeriod
        fields = ["label", "kind", "amount", "basis", "frequency", "start_date", "end_date"]
        widgets = {"label": forms.TextInput, "start_date": DATE, "end_date": DATE}
        labels = {"amount": "Amount each payment (CAD)", "frequency": "Paid", "basis": "Amount is"}
        help_texts = {
            "label": "For example “Co-op at Shopify” or “Part-time job”.",
            "start_date": "The first payday. A one-off is paid on this date.",
            "end_date": "Optional. The last day of the job or term; leave empty if it continues.",
        }


class RecurringExpenseForm(OwnedModelForm):
    class Meta:
        model = RecurringExpense
        fields = [
            "label",
            "amount",
            "frequency",
            "start_date",
            "end_date",
            "category",
            "merchant",
            "is_subscription",
        ]
        widgets = {
            "label": forms.TextInput,
            "merchant": forms.TextInput,
            "start_date": DATE,
            "end_date": DATE,
        }
        labels = {"amount": "Amount each payment (CAD)", "frequency": "Paid"}
        help_texts = {
            "label": "For example “Rent” or “Phone plan”.",
            "start_date": "The first payment date.",
            "end_date": "Optional. The last payment date, like the end of a lease.",
            "category": "Optional. Its budget then counts this expense instead of adding to it.",
            "merchant": "Optional. Who you pay.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current = self.instance.category if self.instance.category_id else None
        self.fields["category"].queryset = category_choices(self.user, current).filter(
            kind=CategoryKind.EXPENSE
        )
