from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone

from apps.banking.models import Account
from apps.core.fields import EncryptedTextField
from apps.core.models import OwnedModel
from apps.core.money import money_field
from apps.core.validators import no_account_numbers
from apps.transactions.models import Category, CategoryKind

from .periods import Period, Span


def today():
    """Today's local date, looked up on each call (a default that names `timezone.localdate`
    itself keeps the function bound at import, which a patched date can't reach; ISSUE-10)."""
    return timezone.localdate()


class RolloverMode(models.TextChoices):
    NONE = "none", "No rollover"
    CARRY_FORWARD = "carry_forward", "Carry forward (leftover or overspend)"
    TO_SAVINGS = "to_savings", "Set leftover aside for savings"


class Budget(OwnedModel):
    """A CAD spending limit for one expense category (and its subcategories) per day, week or
    month, from `start_date` until `end_date` (open-ended when empty). Editing the amount
    changes every period's view; settled rollover periods keep the amount they were settled
    with (`RolloverEntry.budgeted`).

    `rollover_since` is the first day of the period in which the rollover mode (or the period
    length) last changed: rollover counts from there, never backdated. `resettle_from` is set
    when a transaction dated in a settled period changes (see `rollover.mark_changed`): the
    entries from that day on are re-settled from the data."""

    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="budgets")
    period = models.CharField(max_length=10, choices=Period.choices, default=Period.MONTHLY)
    amount = money_field(validators=[MinValueValidator(Decimal("0.01"))])
    start_date = models.DateField(default=timezone.localdate)
    end_date = models.DateField(null=True, blank=True)
    rollover_mode = models.CharField(
        "Rollover", max_length=20, choices=RolloverMode.choices, default=RolloverMode.NONE
    )
    rollover_since = models.DateField(null=True, blank=True, editable=False)
    resettle_from = models.DateField(null=True, blank=True, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "category"],
                name="one_budget_per_category",
                violation_error_message="This category already has a budget.",
            )
        ]

    def __str__(self):
        return f"{self.category} {self.amount} CAD {self.period}"

    def clean(self):
        errors = {}
        if self.category_id:
            if self.category.user_id != self.user_id:
                errors["category"] = "Pick one of your own categories."
            elif self.category.kind != CategoryKind.EXPENSE:
                errors["category"] = "Budgets are for expense categories."
            elif (
                Budget.objects.filter(user_id=self.user_id, category_id=self.category_id)
                .exclude(pk=self.pk)
                .exists()
            ):
                errors["category"] = "This category already has a budget."
        if self.end_date and self.start_date and self.end_date < self.start_date:
            errors["end_date"] = "The end date can't be before the start date."
        if errors:
            raise ValidationError(errors)

    def is_active_during(self, span):
        return self.start_date <= span.end and (
            self.end_date is None or self.end_date >= span.start
        )

    def get_absolute_url(self):
        return reverse("budget_update", kwargs={"pk": self.pk})

    def save(self, *args, **kwargs):
        if self.rollover_mode == RolloverMode.NONE:
            self.rollover_since = None
        elif self.rollover_since is None:
            self.rollover_since = Span.containing(self.period, timezone.localdate()).start
        super().save(*args, **kwargs)

    @property
    def rolls_over(self):
        return self.rollover_mode != RolloverMode.NONE


class RolloverEntry(OwnedModel):
    """One closed period of a budget with rollover on, settled by the daily cron
    (`rollover.settle`) and re-settled when a transaction dated in it changes. Derived from the
    budget and its transactions, never edited by hand.

    `run_start` is the budget's `rollover_since` when it was settled: carry only flows between
    entries of the same run, so changing the mode resets it. `budgeted` is the budget's amount
    when the period was first settled. carry_forward: `carried_out` = budgeted + carried_in -
    spent, either sign. to_savings: nothing carries; `set_aside` is the leftover (never below 0),
    a reminder to move it yourself."""

    budget = models.ForeignKey(Budget, on_delete=models.CASCADE, related_name="rollover_entries")
    run_start = models.DateField()
    period = models.CharField(max_length=10, choices=Period.choices)
    period_start = models.DateField()
    period_end = models.DateField()
    mode = models.CharField(max_length=20, choices=RolloverMode.choices)
    budgeted = money_field()
    carried_in = money_field(default=Decimal("0.00"))
    spent = money_field()
    carried_out = money_field(default=Decimal("0.00"))
    set_aside = money_field(default=Decimal("0.00"))
    unconverted = models.PositiveIntegerField(default=0)  # USD rows with no rate yet
    settled_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["budget", "period_start"]
        constraints = [
            models.UniqueConstraint(
                fields=["budget", "period_start"], name="one_rollover_entry_per_period"
            )
        ]

    def __str__(self):
        return f"{self.budget_id} {self.period_start} {self.mode}"


class FundFrequency(models.TextChoices):
    ONCE = "once", "One-off"
    MONTHLY = "monthly", "Every month"
    QUARTERLY = "quarterly", "Every 3 months"
    HALF_YEARLY = "half_yearly", "Every 6 months"
    YEARLY = "yearly", "Every year"


# How many months a repeating fund's target date moves on after each cycle.
FUND_STEP_MONTHS = {
    FundFrequency.MONTHLY: 1,
    FundFrequency.QUARTERLY: 3,
    FundFrequency.HALF_YEARLY: 6,
    FundFrequency.YEARLY: 12,
}


class FundKind(models.TextChoices):
    FUND = "fund", "Sinking fund"
    GOAL = "goal", "Savings goal"


# Each kind's pages: (URL name prefix, singular noun, list page title).
KIND_PAGES = {
    FundKind.FUND: ("fund", "fund", "Sinking funds"),
    FundKind.GOAL: ("goal", "goal", "Goals"),
}


class SinkingFund(OwnedModel):
    """Money put by for a planned big cost (a trip, a laptop, tuition): a CAD target by a date.
    A savings goal ("$10k by August") is a row of kind goal: the same maths, the same split of
    a shared account and the same tally, but one-off only and on its own Goals page.

    Saved so far is the linked account's balance in CAD (shared fairly when several funds link
    the same account, see `funds.py`), or with no account, `starting_amount` plus the fund's
    adjustments ("Add to fund", "Take out"). A repeating fund starts a new cycle the day after
    each target date, its date moving on by the frequency. The name is encrypted, so lists sort
    by date, then name in Python. Archived funds count nowhere."""

    name = EncryptedTextField(validators=[no_account_numbers])
    target_amount = money_field(
        verbose_name="Target (CAD)", validators=[MinValueValidator(Decimal("0.01"))]
    )
    start_date = models.DateField("Saving from", default=today)
    target_date = models.DateField("Needed by")
    frequency = models.CharField(
        "Repeats", max_length=12, choices=FundFrequency.choices, default=FundFrequency.ONCE
    )
    account = models.ForeignKey(
        Account,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sinking_funds",
        verbose_name="Linked account",
    )
    starting_amount = money_field(
        verbose_name="Already saved (CAD)",
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    archived = models.BooleanField(default=False)
    kind = models.CharField(
        max_length=4, choices=FundKind.choices, default=FundKind.FUND, editable=False
    )

    class Meta:
        ordering = ["target_date", "start_date"]

    def __str__(self):
        return self.name

    @property
    def repeats(self):
        return self.frequency != FundFrequency.ONCE

    @property
    def step_months(self):
        return FUND_STEP_MONTHS.get(self.frequency)

    @property
    def is_goal(self):
        return self.kind == FundKind.GOAL

    @property
    def noun(self):
        return KIND_PAGES[self.kind][1]

    @property
    def list_title(self):
        return KIND_PAGES[self.kind][2]

    def _url(self, action):
        return reverse(f"{KIND_PAGES[self.kind][0]}_{action}", kwargs={"pk": self.pk})

    @property
    def list_url(self):
        return reverse(f"{KIND_PAGES[self.kind][0]}_list")

    @property
    def update_url(self):
        return self._url("update")

    @property
    def add_url(self):
        return self._url("add")

    @property
    def take_out_url(self):
        return self._url("take_out")

    @property
    def archive_url(self):
        return self._url("archive")

    @property
    def delete_url(self):
        return self._url("delete")

    def clean(self):
        errors = {}
        if self.target_date and self.start_date and self.target_date < self.start_date:
            errors["target_date"] = "The date it's needed by can't be before saving starts."
        if self.kind == FundKind.GOAL and self.frequency != FundFrequency.ONCE:
            errors["frequency"] = "A goal is one-off: it doesn't repeat."
        if self.account_id:
            if self.account.user_id != self.user_id:
                errors["account"] = "Pick one of your own accounts."
            elif self.account.is_debt:
                errors["account"] = "Link a savings, chequing or investment account, not a debt."
        if errors:
            raise ValidationError(errors)

    def get_absolute_url(self):
        return self._url("detail")


class FundAdjustment(OwnedModel):
    """Money added to (positive) or taken out of (negative) a fund with no linked account, on a
    date. Only the fund's own record: nothing moves money."""

    fund = models.ForeignKey(SinkingFund, on_delete=models.CASCADE, related_name="adjustments")
    date = models.DateField(default=timezone.localdate)
    amount = money_field()

    class Meta:
        ordering = ["date", "created_at"]

    def __str__(self):
        return f"{self.fund_id} {self.date} {self.amount}"

    def clean(self):
        errors = {}
        if self.fund_id and self.fund.user_id != self.user_id:
            errors["fund"] = "Pick one of your own funds."
        if self.amount is not None and self.amount == 0:
            errors["amount"] = "Enter an amount."
        if errors:
            raise ValidationError(errors)
