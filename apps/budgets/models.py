from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone

from apps.core.models import OwnedModel
from apps.core.money import money_field
from apps.transactions.models import Category, CategoryKind

from .periods import Period


class Budget(OwnedModel):
    """A CAD spending limit for one expense category (and its subcategories) per day, week or
    month, from `start_date` until `end_date` (open-ended when empty). Editing the amount
    changes every period; rollover and per-period history arrive in Milestone 5."""

    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="budgets")
    period = models.CharField(max_length=10, choices=Period.choices, default=Period.MONTHLY)
    amount = money_field(validators=[MinValueValidator(Decimal("0.01"))])
    start_date = models.DateField(default=timezone.localdate)
    end_date = models.DateField(null=True, blank=True)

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
