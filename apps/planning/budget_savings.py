"""What a budget saves: a category's recent average monthly spending against a new budget.

The average is runway's (`runway.spending`): net spending over the last DEFAULT_TRAILING full
months the user's transactions cover, counted as budgets count it (the category and its
subcategories, expense rows in CAD, USD converted at the row's date), with one-off spending
(`transactions.oneoffs`) left out. A weekly or daily budget is compared as its average month
(365 / 12 days). The saving is the average less the budget, a month and a year (12 months); it
is negative when the budget is above recent spending. Everything is Decimal, in Python."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from apps.budgets.periods import CENT, PER_DAY, Period
from apps.insights import trends
from apps.transactions.models import Category
from apps.transactions.oneoffs import LeftOut

from . import runway

ZERO = Decimal("0.00")
DAYS_PER_MONTH = Decimal(365) / 12
MONTHS_PER_YEAR = 12


def _cents(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def monthly(amount, period):
    """A budget of `amount` per `period` as an average month, to the cent."""
    if period == Period.MONTHLY:
        return _cents(amount)
    multiplier, divisor = PER_DAY[period]
    return _cents(amount * multiplier * DAYS_PER_MONTH / divisor)


@dataclass(frozen=True)
class BudgetSavings:
    spans: tuple  # the full months averaged, oldest first (empty: no full month yet)
    average: Decimal | None  # recent spending a month in the category; None without a month
    budget: Decimal  # the new budget as an average month
    one_offs: LeftOut  # the category's one-off spending in those months, left out

    @property
    def per_month(self):
        """Recent spending less the budget, a month; None without a full month."""
        return None if self.average is None else self.average - self.budget

    @property
    def per_year(self):
        return None if self.per_month is None else self.per_month * MONTHS_PER_YEAR


def budget_savings(user, category, amount, period, today):
    """BudgetSavings for a budget of `amount` per `period` on `category` (the user's own
    expense category; a top-level one counts its subcategories, as budgets do) on `today`."""
    budget = monthly(amount, period)
    spending = runway.spending(user, today)
    if not spending.spans:
        return BudgetSavings((), None, budget, LeftOut())
    ids = {category.pk} | set(
        Category.objects.for_user(user).filter(parent=category).values_list("pk", flat=True)
    )
    starts = {span.start for span in spending.spans}
    rows = trends.expense_rows(
        user,
        spending.spans[0].start,
        spending.spans[-1].end,
        exclude=spending.one_offs.excluded,
    ).rows
    total = sum(
        (r.spent for r in rows if r.category_id in ids and r.day.replace(day=1) in starts), ZERO
    )
    average = _cents(max(total, ZERO) / len(spending.spans))
    one_offs = LeftOut(
        tuple(i for i in spending.one_offs.items if i.transaction.category_id in ids)
    )
    return BudgetSavings(tuple(spending.spans), average, budget, one_offs)
