from decimal import Decimal

from django import forms
from django.core.validators import MinValueValidator

from apps.core.forms import OwnedModelForm
from apps.core.validators import no_account_numbers
from apps.transactions.forms import category_choices
from apps.transactions.models import CategoryKind

from .models import (
    ROOM_HELP,
    Basis,
    ContributionRoom,
    IncomePeriod,
    RecurringExpense,
    RoomKind,
    Term,
    TermKind,
    TuitionYear,
)
from .schedule import Frequency

DATE = forms.DateInput(attrs={"type": "date"})


class TermFieldMixin:
    """Item forms show the `term` link only when the view asks (`terms=True`: term mode is on).
    Without the field, saving leaves an item's link as it was."""

    def _setup_term(self, terms):
        if not terms:
            self.fields.pop("term", None)
            return
        field = self.fields["term"]
        field.empty_label = "None"
        field.label_from_instance = lambda term: (
            f"{term.name} ({term.get_kind_display()}, {term.start_date:%b %Y})"
        )
        field.help_text = "Optional. Shows it on that term's page; the plan counts it either way."


class IncomePeriodForm(TermFieldMixin, OwnedModelForm):
    class Meta:
        model = IncomePeriod
        fields = ["label", "kind", "amount", "basis", "frequency", "start_date", "end_date", "term"]
        widgets = {"label": forms.TextInput, "start_date": DATE, "end_date": DATE}
        labels = {"amount": "Amount each payment (CAD)", "frequency": "Paid", "basis": "Amount is"}
        help_texts = {
            "label": "For example “Co-op at Shopify” or “Part-time job”.",
            "start_date": "The first payday. A one-off is paid on this date.",
            "end_date": "Optional. The last day of the job or term; leave empty if it continues.",
        }

    def __init__(self, *args, terms=False, **kwargs):
        super().__init__(*args, **kwargs)
        self._setup_term(terms)


class RecurringExpenseForm(TermFieldMixin, OwnedModelForm):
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
            "term",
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

    def __init__(self, *args, terms=False, **kwargs):
        super().__init__(*args, **kwargs)
        self._setup_term(terms)
        current = self.instance.category if self.instance.category_id else None
        self.fields["category"].queryset = category_choices(self.user, current).filter(
            kind=CategoryKind.EXPENSE
        )


class TuitionYearForm(OwnedModelForm):
    class Meta:
        model = TuitionYear
        fields = ["year", "tuition", "carried_forward"]
        labels = {
            "tuition": "Eligible tuition (CAD)",
            "carried_forward": "Unused tuition carried in (CAD)",
        }
        help_texts = {
            "tuition": "Box 23 of your T2202 for the year, or your best guess.",
            "carried_forward": (
                "Optional. The unused federal tuition carried forward to this year on your notice"
                " of assessment. Leave empty to use what the estimate carries over from earlier"
                " years."
            ),
        }


class ContributionRoomForm(OwnedModelForm):
    class Meta:
        model = ContributionRoom
        fields = ["kind", "year", "room", "note"]
        labels = {"room": "Room (CAD)", "note": "Note (optional)"}
        widgets = {"note": forms.TextInput}
        help_texts = {"note": "Where the figure came from, say. No account numbers."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        kind = self.data.get("kind") or self.initial.get("kind") or self.instance.kind
        if kind in RoomKind.values:
            self.fields["room"].help_text = ROOM_HELP[kind]
        else:
            self.fields["room"].help_text = " ".join(
                f"{RoomKind(k).label}: {text}" for k, text in ROOM_HELP.items()
            )


class FhsaSettingsForm(forms.Form):
    opened_year = forms.IntegerField(
        label="Year your first FHSA opened",
        required=False,
        min_value=2023,
        max_value=2100,
        help_text="FHSA room starts that year: $8,000 a year, up to $40,000 in all.",
    )
    contributed_before = forms.DecimalField(
        label="Contributed before the app's records start (CAD)",
        required=False,
        min_value=0,
        max_digits=14,
        decimal_places=2,
        help_text=(
            "Optional. Everything you put into an FHSA before the earliest FHSA transaction the"
            " app has, so the estimate counts it toward the yearly and lifetime limits."
        ),
    )


class NetPayTryForm(forms.Form):
    gross = forms.DecimalField(
        label="Gross pay for the year (CAD)",
        min_value=0,
        max_value=10_000_000,
        decimal_places=2,
        required=False,
    )


class TermForm(OwnedModelForm):
    class Meta:
        model = Term
        fields = ["kind", "name", "start_date", "end_date"]
        widgets = {"name": forms.TextInput, "start_date": DATE, "end_date": DATE}
        labels = {"start_date": "First day", "end_date": "Last day"}
        help_texts = {
            "name": "For example “Winter 2027 co-op” or “Fall 2027 term”.",
            "end_date": "Changing the dates doesn't move the income and expenses linked to it.",
        }


MONEY = {"min_value": 0, "max_value": 10_000_000, "decimal_places": 2, "required": False}


class TermTemplateForm(forms.Form):
    """A new term from its template (`kind` from the URL): the term and, for each amount
    filled in, an income period or recurring expense for the term's dates."""

    name = forms.CharField(max_length=100, validators=[no_account_numbers])
    start_date = forms.DateField(label="First day", widget=DATE)
    end_date = forms.DateField(label="Last day", widget=DATE)
    pay = forms.DecimalField(
        **MONEY, validators=[MinValueValidator(Decimal("0.01"))], label="Pay each payment (CAD)"
    )
    pay_basis = forms.ChoiceField(choices=Basis.choices, label="Pay is")
    pay_frequency = forms.ChoiceField(
        choices=[c for c in Frequency.choices if c[0] != Frequency.ONCE], label="Paid"
    )
    rent = forms.DecimalField(
        **MONEY, validators=[MinValueValidator(Decimal("0.01"))], label="Rent each month (CAD)"
    )
    tuition = forms.DecimalField(
        **MONEY, validators=[MinValueValidator(Decimal("0.01"))], label="Tuition (CAD)"
    )

    def __init__(self, *args, kind, **kwargs):
        super().__init__(*args, **kwargs)
        self.kind = kind
        school = kind == TermKind.SCHOOL
        self.fields["pay_basis"].initial = Basis.NET if school else Basis.GROSS
        self.fields["pay_frequency"].initial = Frequency.BIWEEKLY
        if school:
            self.fields["name"].help_text = "For example “Fall 2027 term”."
            self.fields["pay"].label = "Part-time pay each payment (CAD)"
            self.fields["pay"].help_text = "Optional. Leave empty if you won't work this term."
            self.fields["rent"].help_text = "Optional. Paid monthly from the first day."
            self.fields["tuition"].help_text = "Optional. Counted once, on the first day."
        else:
            self.fields.pop("tuition")
            self.fields["name"].help_text = "For example “Winter 2027 co-op at Shopify”."
            self.fields[
                "pay"
            ].help_text = (
                "Optional. Paid from the first day to the last; the first payday is the first day."
            )
            self.fields[
                "rent"
            ].help_text = "Optional. If you rent near the job; paid monthly from the first day."

    def clean(self):
        data = super().clean()
        start, end = data.get("start_date"), data.get("end_date")
        if start and end and end < start:
            self.add_error("end_date", "The last day can't be before the first day.")
        return data
