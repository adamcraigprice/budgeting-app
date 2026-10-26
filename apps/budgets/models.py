from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone

from apps.core.models import OwnedModel
from apps.core.money import money_field
from apps.transactions.models import Category, CategoryKind

from .periods import Period, Span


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
