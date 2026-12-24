from decimal import Decimal

from django import forms
from django.core.validators import MinValueValidator

from apps.core import dates
from apps.core.forms import OwnedModelForm
from apps.core.validators import no_account_numbers
from apps.transactions.forms import category_choices
from apps.transactions.models import Category, CategoryKind

from . import scenarios
from .models import (
    ROOM_HELP,
    Basis,
    ContributionRoom,
    IncomePeriod,
    RecurringExpense,
    RoomKind,
    Term,
    TermKind,
    Trip,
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
            "start_date": "The first payment, or the next one due.",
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


class TripForm(OwnedModelForm):
    class Meta:
        model = Trip
        fields = ["name", "start_date", "end_date"]
        widgets = {"name": forms.TextInput, "start_date": DATE, "end_date": DATE}
        labels = {"start_date": "First day", "end_date": "Last day"}
        help_texts = {
            "name": "For example “Montreal” or “Summer in Lisbon”. Only you see it.",
            "end_date": (
                "Up to 90 days. Every expense in these dates is left out of forecasts as one-off"
                " spending, except recurring bills like rent."
            ),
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


# --- Scenarios (a GET form: nothing is saved) ---

POSITIVE = [MinValueValidator(Decimal("0.01"))]
LEVER_NEEDS = {
    scenarios.Kind.SET: ("category", "amount"),
    scenarios.Kind.CUT: ("category", "percent"),
    scenarios.Kind.HABIT: ("category", "times"),
    scenarios.Kind.ADD_EXPENSE: ("amount",),
    scenarios.Kind.ONE_OFF: ("amount", "start"),
    scenarios.Kind.CANCEL_EXPENSE: ("expense",),
    scenarios.Kind.ADD_INCOME: ("amount",),
    scenarios.Kind.CHANGE_INCOME: ("income",),
}
NEEDS_WORDS = {
    "category": "a category",
    "amount": "an amount",
    "percent": "a percentage",
    "times": "how many times a week",
    "start": "a date",
    "expense": "which expense",
    "income": "which income",
}


def _choice_label(item):
    """A recurring expense or income in a list: "Rent ($780.00 monthly, ends Dec 31, 2026)"."""
    ends = f", ends {dates.full(item.end_date)}" if item.end_date else ""
    return f"{item.label} (${item.amount:,.2f} {item.get_frequency_display().lower()}{ends})"


class LeverForm(forms.Form):
    """One change in a scenario. Which fields count depends on `kind` (LEVER_NEEDS); the
    page shows only those with JavaScript on, and all of them with hints without it."""

    kind = forms.ChoiceField(
        choices=[("", "No change")] + list(scenarios.Kind.CHOICES), required=False, label="Change"
    )
    category = forms.ModelChoiceField(
        queryset=Category.objects.none(), required=False, empty_label="Pick a category"
    )
    amount = forms.DecimalField(
        min_value=0, max_value=10_000_000, decimal_places=2, required=False, label="Amount (CAD)"
    )
    per = forms.ChoiceField(choices=scenarios.Per.CHOICES, required=False, label="Per")
    percent = forms.DecimalField(
        min_value=Decimal("0.1"),
        max_value=100,
        decimal_places=1,
        required=False,
        label="Cut by (%)",
    )
    times = forms.DecimalField(
        min_value=0, max_value=50, decimal_places=1, required=False, label="Times a week"
    )
    cost = forms.DecimalField(
        **MONEY,
        validators=POSITIVE,
        label="Cost each time (CAD)",
        help_text="Optional. Leave empty to use your average purchase in that category.",
    )
    frequency = forms.ChoiceField(
        choices=[c for c in Frequency.choices if c[0] != Frequency.ONCE],
        required=False,
        label="How often",
    )
    basis = forms.ChoiceField(choices=Basis.choices, required=False, label="Amount is")
    start = forms.DateField(
        required=False,
        widget=DATE,
        label="From (or the date)",
        help_text="Optional except for a one-off. Empty: from the start of the scenario.",
    )
    end = forms.DateField(
        required=False, widget=DATE, label="Until", help_text="Optional. Empty: for good."
    )
    expense = forms.ModelChoiceField(
        queryset=RecurringExpense.objects.none(), required=False, empty_label="Pick an expense"
    )
    income = forms.ChoiceField(choices=(), required=False, label="Income")

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        categories = Category.objects.for_user(user).filter(
            kind=CategoryKind.EXPENSE, parent=None, archived=False
        )
        self.fields["category"].queryset = categories.order_by("name")
        self.fields["category"].help_text = "A top-level expense category."
        self.fields["expense"].queryset = RecurringExpense.objects.for_user(user)
        self.fields["expense"].label_from_instance = _choice_label
        incomes = sorted(
            IncomePeriod.objects.for_user(user), key=lambda i: (i.start_date, i.label.casefold())
        )
        self.incomes = {str(item.pk): item for item in incomes}
        self.fields["income"].choices = [
            ("", "Pick income"),
            (scenarios.ALL_INCOME, "All income"),
        ] + [(pk, _choice_label(item)) for pk, item in self.incomes.items()]
        self.fields["frequency"].initial = Frequency.MONTHLY
        self.fields["basis"].initial = Basis.NET
        self.fields["per"].initial = scenarios.Per.MONTH
        self.fields[
            "amount"
        ].help_text = "For a change to income: the new amount each payment, or empty to stop it."

    def clean(self):
        data = super().clean()
        kind = data.get("kind")
        if not kind:
            return data
        for name in LEVER_NEEDS[kind]:
            if data.get(name) in (None, "") and name not in self.errors:
                self.add_error(name, f"This change needs {NEEDS_WORDS[name]}.")
        if kind in (scenarios.Kind.ADD_EXPENSE, scenarios.Kind.ONE_OFF, scenarios.Kind.ADD_INCOME):
            if (
                data.get("amount") is not None
                and data["amount"] <= 0
                and "amount" not in self.errors
            ):
                self.add_error("amount", "Enter an amount over $0.")
        start, end = data.get("start"), data.get("end")
        if start and end and end < start:
            self.add_error("end", "The end can't be before the start.")
        if kind == scenarios.Kind.CHANGE_INCOME:
            if data.get("income") == scenarios.ALL_INCOME and data.get("amount"):
                self.add_error("amount", "All income can only be stopped: leave the amount empty.")
        return data

    def lever(self):
        """The change as a scenarios.Lever, or None for an empty slot."""
        data = self.cleaned_data
        kind = data.get("kind")
        if not kind:
            return None
        income = data.get("income")
        return scenarios.Lever(
            kind=kind,
            category=data.get("category"),
            amount=data.get("amount"),
            per=data.get("per") or scenarios.Per.MONTH,
            percent=data.get("percent"),
            times=data.get("times"),
            cost=data.get("cost"),
            frequency=data.get("frequency") or Frequency.MONTHLY,
            basis=data.get("basis") or Basis.NET,
            start=data.get("start"),
            end=data.get("end"),
            expense=data.get("expense"),
            income=self.incomes.get(income) if income and income != scenarios.ALL_INCOME else None,
        )


class ScenarioInput:
    """A scenario from a query string: `months` (3, 6 or 12) and up to MAX_LEVERS levers
    `l0-kind`, `l0-category`, ... (scenarios.query writes the same names)."""

    def __init__(self, user, data):
        self.user = user
        self.data = data
        try:
            months = int(data.get("months", scenarios.DEFAULT_HORIZON))
        except (TypeError, ValueError):
            months = scenarios.DEFAULT_HORIZON
        self.months = months if months in scenarios.HORIZONS else scenarios.DEFAULT_HORIZON
        used = [i for i in range(scenarios.MAX_LEVERS) if data.get(f"l{i}-kind")]
        self.bound = bool(used)
        count = (max(used) + 1) if used else 0
        self.forms = [LeverForm(data, prefix=f"l{i}", user=user) for i in range(count)]
        if count < scenarios.MAX_LEVERS:
            # One empty slot to add another change.
            self.forms.append(LeverForm(prefix=f"l{count}", user=user))

    def is_valid(self):
        return self.bound and all(form.is_valid() for form in self.forms if form.is_bound)

    @property
    def levers(self):
        return [lever for form in self.forms if form.is_bound for lever in [form.lever()] if lever]

    def errors_text(self, names=None):
        """Every error as one line, for the chat ("change 1, amount: ..."), with field names
        swapped through `names` (the chat tool's own argument names)."""
        names = names or {}
        parts = []
        for index, form in enumerate(self.forms, start=1):
            if not form.is_bound:
                continue
            for name, errors in form.errors.items():
                shown = names.get(name, name)
                where = f"change {index}" + ("" if name == "__all__" else f", {shown}")
                parts.append(f"{where}: {' '.join(errors)}")
        return "; ".join(parts)
