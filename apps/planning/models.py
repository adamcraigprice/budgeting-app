from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone

from apps.core.fields import EncryptedTextField
from apps.core.models import OwnedModel
from apps.core.money import money_field
from apps.core.validators import no_account_numbers
from apps.transactions.models import Category, CategoryKind

from .schedule import Frequency, dates_between


class IncomeKind(models.TextChoices):
    SALARY = "salary"
    COOP = "coop", "Co-op"
    SIDE = "side", "Side income"
    ONE_OFF = "one_off", "One-off"
    OTHER = "other"


class Basis(models.TextChoices):
    GROSS = "gross", "Gross (before tax)"
    NET = "net", "Net (take-home)"


class IncomeSource(models.TextChoices):
    USER = "user"
    AI = "ai", "AI"


class ExpenseSource(models.TextChoices):
    DETECTED = "detected"
    USER = "user"
    AI = "ai", "AI"


class TermKind(models.TextChoices):
    COOP = "coop", "Co-op"
    SCHOOL = "school", "School"


class Term(OwnedModel):
    """A co-op or school term (term mode): a named date range that groups income periods and
    recurring expenses on one page. It's a layer on the plan, not part of it: the plan counts
    every item by its own dates, linked to a term or not, so turning term mode off changes no
    numbers. The name is encrypted, so lists sort by date, then name in Python."""

    kind = models.CharField(max_length=6, choices=TermKind.choices)
    name = EncryptedTextField(validators=[no_account_numbers])
    start_date = models.DateField()
    end_date = models.DateField()

    class Meta:
        ordering = ["start_date", "end_date"]

    def __str__(self):
        return self.name

    @property
    def label(self):
        return self.name

    @property
    def days(self):
        return (self.end_date - self.start_date).days + 1

    def clean(self):
        if self.end_date and self.start_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "The end date can't be before the start date."})

    def get_absolute_url(self):
        return reverse("term_detail", kwargs={"pk": self.pk})


MAX_TRIP_DAYS = 90


class Trip(OwnedModel):
    """A trip away (planning → Trips): every expense in its dates is one-off spending that
    forecasts leave out, except recurring bills that fall inside (transactions/oneoffs.py). At
    most MAX_TRIP_DAYS days, counting both ends. The name is encrypted, never sent to the AI, so
    lists sort by date, then name in Python."""

    name = EncryptedTextField(validators=[no_account_numbers])
    start_date = models.DateField()
    end_date = models.DateField()

    class Meta:
        ordering = ["-start_date", "-end_date"]

    def __str__(self):
        return self.name

    @property
    def label(self):
        return self.name

    @property
    def days(self):
        return (self.end_date - self.start_date).days + 1

    def holds(self, day):
        return self.start_date <= day <= self.end_date

    def clean(self):
        if not (self.start_date and self.end_date):
            return
        if self.end_date < self.start_date:
            raise ValidationError({"end_date": "The end date can't be before the start date."})
        if self.days > MAX_TRIP_DAYS:
            raise ValidationError({"end_date": f"A trip can be at most {MAX_TRIP_DAYS} days long."})

    def get_absolute_url(self):
        return reverse("trip_update", kwargs={"pk": self.pk})


class DatedAmount(OwnedModel):
    """A CAD amount paid at a frequency from `start_date` until `end_date` (open-ended when
    empty). The label is encrypted, so lists sort in Python."""

    label = EncryptedTextField(validators=[no_account_numbers])
    amount = money_field(validators=[MinValueValidator(Decimal("0.01"))])
    frequency = models.CharField(
        max_length=12, choices=Frequency.choices, default=Frequency.MONTHLY
    )
    start_date = models.DateField(default=timezone.localdate)
    end_date = models.DateField(null=True, blank=True)
    # Term mode's link to a term; kept (and ignored) while term mode is off.
    term = models.ForeignKey(
        Term,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="%(class)ss",
    )

    class Meta:
        abstract = True

    def __str__(self):
        return self.label

    def clean(self):
        errors = {}
        if self.end_date and self.start_date and self.end_date < self.start_date:
            errors["end_date"] = "The end date can't be before the start date."
        if self.term_id and self.term.user_id != self.user_id:
            errors["term"] = "Pick one of your own terms."
        if errors:
            raise ValidationError(errors)

    def payment_dates(self, start, end):
        return dates_between(self.frequency, self.start_date, self.end_date, start, end)

    def total_between(self, start, end):
        return self.amount * len(self.payment_dates(start, end))

    def is_active_on(self, day):
        """Started by `day` and not yet ended (a one-off counts only until its date)."""
        last = self.start_date if self.frequency == Frequency.ONCE else self.end_date
        return self.start_date <= day and (last is None or last >= day)

    def has_ended(self, today=None):
        today = today or timezone.localdate()
        last = self.start_date if self.frequency == Frequency.ONCE else self.end_date
        return last is not None and last < today


class IncomePeriod(DatedAmount):
    """Pay from a job, co-op term, side work or a one-off. Gross amounts count after their
    estimated deductions (netpay.py); `term` links one to a term in term mode."""

    kind = models.CharField(max_length=10, choices=IncomeKind.choices, default=IncomeKind.SALARY)
    basis = models.CharField(max_length=5, choices=Basis.choices, default=Basis.NET)
    source = models.CharField(max_length=4, choices=IncomeSource.choices, default=IncomeSource.USER)

    def get_absolute_url(self):
        return reverse("income_update", kwargs={"pk": self.pk})


class RecurringExpense(DatedAmount):
    """A planned cost that repeats (rent, a phone plan, tuition) with optional expense category
    and merchant. Confirming a charge detected from transactions (planning/recurring.py) makes
    one with source detected."""

    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recurring_expenses",
    )
    merchant = EncryptedTextField(blank=True, validators=[no_account_numbers])
    is_subscription = models.BooleanField("subscription", default=False)
    source = models.CharField(
        max_length=8, choices=ExpenseSource.choices, default=ExpenseSource.USER
    )

    def clean(self):
        errors = {}
        try:
            super().clean()
        except ValidationError as error:
            errors.update(error.message_dict)
        if self.category_id:
            if self.category.user_id != self.user_id:
                errors["category"] = "Pick one of your own categories."
            elif self.category.kind != CategoryKind.EXPENSE:
                errors["category"] = "Pick an expense category."
        if errors:
            raise ValidationError(errors)

    def get_absolute_url(self):
        return reverse("expense_update", kwargs={"pk": self.pk})


class RecurringDismissal(OwnedModel):
    """A detected recurring charge the user dismissed: that merchant (by `merchant_key`, the
    casefolded cleaned name transactions carry) isn't offered again until they restore it."""

    merchant_key = models.CharField(max_length=100)
    # The cleaned merchant name as it was shown, for the dismissed list.
    merchant_name = models.CharField(max_length=100, validators=[no_account_numbers])

    class Meta:
        ordering = ["merchant_key"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "merchant_key"],
                name="one_dismissal_per_merchant",
                violation_error_message="That merchant is already dismissed.",
            )
        ]

    def __str__(self):
        return self.merchant_name

    @property
    def label(self):
        return self.merchant_name


class TuitionYear(OwnedModel):
    """Eligible tuition for a calendar year (box 23 of the T2202) for the federal tuition credit
    in the net pay estimate. `carried_forward` overrides the unused amount the estimate carries
    in from earlier years, from the notice of assessment."""

    year = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(2000), MaxValueValidator(2100)]
    )
    tuition = money_field(default=Decimal("0.00"), validators=[MinValueValidator(Decimal("0"))])
    carried_forward = money_field(
        null=True, blank=True, validators=[MinValueValidator(Decimal("0"))]
    )

    class Meta:
        ordering = ["year"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "year"],
                name="one_tuition_row_per_year",
                violation_error_message="You already have tuition for this year.",
            )
        ]

    def __str__(self):
        return f"Tuition {self.year}"

    @property
    def label(self):
        return str(self)

    def get_absolute_url(self):
        return reverse("tuition_update", kwargs={"pk": self.pk})


class RoomKind(models.TextChoices):
    """The registered accounts with contribution room. Values match `AccountType`."""

    TFSA = "tfsa", "TFSA"
    FHSA = "fhsa", "FHSA"
    RRSP = "rrsp", "RRSP"


ROOM_HELP = {
    RoomKind.TFSA: (
        "Your TFSA contribution room on January 1 of this year, from CRA My Account (it already"
        " counts last year's withdrawals)."
    ),
    RoomKind.FHSA: (
        "Your FHSA participation room for this year, from CRA My Account or your notice of"
        " assessment."
    ),
    RoomKind.RRSP: (
        "Your RRSP deduction limit for this year from your notice of assessment, less any unused"
        " contributions shown there. It covers contributions from the 61st day of the year to the"
        " 60th day of the next (about March 2 to March 1)."
    ),
}


class ContributionRoom(OwnedModel):
    """The room CRA gives for one registered account type in one year, entered by the user. It
    always wins over the app's estimate (planning/contributions.py). Room is per person, so
    every account of the type shares it. Negative room is an overcontribution CRA carried in."""

    kind = models.CharField("account type", max_length=4, choices=RoomKind.choices)
    year = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(2009), MaxValueValidator(2100)]
    )
    room = money_field(help_text="In CAD.")
    note = EncryptedTextField(blank=True, validators=[no_account_numbers])

    class Meta:
        ordering = ["kind", "-year"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "kind", "year"],
                name="one_room_per_kind_per_year",
                violation_error_message="You already entered room for this account type and year.",
            )
        ]

    def __str__(self):
        return f"{self.get_kind_display()} room {self.year}"

    @property
    def label(self):
        return str(self)

    def clean(self):
        if self.kind == RoomKind.FHSA and self.year is not None and self.year < 2023:
            raise ValidationError({"year": "FHSAs started in 2023."})

    def get_absolute_url(self):
        return reverse("room_update", kwargs={"pk": self.pk})
