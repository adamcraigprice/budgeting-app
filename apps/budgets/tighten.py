""" "Tighten my budget this week": a spending cap for the rest of this week in each category the
user can cut back on, worked out in Python so the AI only explains it.

For each top-level expense category, the usual week is the average net spending of the
USUAL_WEEKS full weeks before this one (fewer when the transactions start later,
`transactions.coverage`), one-off spending (`transactions.oneoffs`: trips, large single
purchases) left out unless asked for; this week's spending is always the actual. The
cap starts from the usual week (or the category's budget for the week when that's lower), is cut
by TRIM and rounded down to ROUND_TO dollars, and is never below what's already spent this week.
What's left of the cap is spread over the days left (today included). Categories holding a
recurring expense that's active today (rent, a phone plan) are fixed costs and left out, and so
is spending with no category.

CAD, Decimal; USD rows count at the Bank of Canada rate on their date, as on the budgets page."""

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import ROUND_DOWN, ROUND_FLOOR, Decimal

from apps.core import fx
from apps.core.money import Currency
from apps.planning.models import RecurringExpense
from apps.transactions.coverage import covered_before, first_transaction_date
from apps.transactions.models import Category, CategoryKind, Transaction, TransactionKind
from apps.transactions.oneoffs import LeftOut, OneOffs

from . import summary
from .periods import CENT, Period, Span, convert

ZERO = Decimal("0.00")
# Full weeks before this one that make the usual week.
USUAL_WEEKS = 8
# How much the cap cuts from the usual week (or the budget, when lower).
TRIM = Decimal("0.20")
# Caps are rounded down to whole multiples of this many dollars.
ROUND_TO = Decimal("5")
# Categories listed, most to save first.
MAX_CATEGORIES = 8


@dataclass
class Cap:
    category: Category
    usual: Decimal  # average week before this one
    budget_row: summary.BudgetRow | None  # its budget for this week, when it has one
    spent: Decimal  # this week so far
    cap: Decimal  # for the whole week
    over_pace: bool  # spent more than the budget's share of the days gone

    @property
    def budget(self):
        """What its budget can spend this week, any carry counted."""
        return self.budget_row.available if self.budget_row else None

    @property
    def left(self):
        return self.cap - self.spent

    @property
    def saves(self):
        """Less than a usual week, if the cap holds."""
        return max(self.usual - self.cap, ZERO)


@dataclass
class Tightening:
    span: Span  # this Monday-to-Sunday week
    today: object
    caps: list = field(default_factory=list)
    fixed: list = field(default_factory=list)  # category names left out as fixed costs
    unconverted: int = 0  # USD rows left out for want of a rate
    # The one-offs in the usual weeks: left out of them, or counted with include_one_offs.
    one_offs: LeftOut = field(default_factory=LeftOut)

    @property
    def days_left(self):
        return (self.span.end - self.today).days + 1

    def per_day(self, cap):
        return (cap.left / self.days_left).quantize(CENT, rounding=ROUND_DOWN)

    @property
    def total_saves(self):
        return sum((cap.saves for cap in self.caps), ZERO)

    @property
    def monthly_saves(self):
        """total_saves every week, as an amount for this calendar month."""
        month = Span.containing(Period.MONTHLY, self.today)
        return convert(self.total_saves, Period.WEEKLY, month)


def _cap(reference, spent):
    trimmed = reference * (1 - TRIM) / ROUND_TO
    cap = trimmed.to_integral_value(rounding=ROUND_FLOOR) * ROUND_TO
    return max(cap.quantize(CENT), spent)


def week(user, today, include_one_offs=False):
    """The caps for the week holding `today`, the usual week without one-offs unless
    `include_one_offs`."""
    span = Span.containing(Period.WEEKLY, today)
    result = Tightening(span, today)
    weeks = covered_before(first_transaction_date(user), span, USUAL_WEEKS)
    first = weeks[0].start if weeks else span.start
    categories = {
        c.pk: c for c in Category.objects.for_user(user).filter(kind=CategoryKind.EXPENSE)
    }

    def top(category_id):
        category = categories.get(category_id)
        if category is None:
            return None
        return categories.get(category.parent_id, category)

    fixed = set()
    for expense in RecurringExpense.objects.for_user(user).filter(category__isnull=False):
        found = top(expense.category_id)
        if found is not None and expense.is_active_on(today):
            fixed.add(found.pk)
    result.fixed = sorted((categories[pk].name for pk in fixed), key=str.casefold)

    def counted(category_id):
        category = top(category_id)
        return category is not None and category.pk not in fixed

    # Only the one-offs in categories with a cap: the others aren't in any usual week.
    found = OneOffs.for_user(user, first, span.start - timedelta(days=1))
    items = tuple(i for i in found.items() if counted(i.transaction.category_id))
    result.one_offs = LeftOut(items, include_one_offs)
    excluded = result.one_offs.excluded

    rows = list(
        Transaction.objects.for_user(user)
        .filter(kind=TransactionKind.EXPENSE, date__gte=first, date__lte=span.end)
        .values_list("pk", "date", "amount", "currency", "category_id")
    )
    rates = fx.rates_for(row[1] for row in rows if row[3] != Currency.CAD)
    before, this_week = {}, {}
    for pk, day, amount, currency, category_id in rows:
        category = top(category_id)
        if category is None or category.pk in fixed or pk in excluded:
            continue
        cad = rates.to_cad(amount, currency, day)
        if cad is None:
            result.unconverted += 1
            continue
        totals = this_week if day >= span.start else before
        totals[category.pk] = totals.get(category.pk, ZERO) - cad

    budgets = {}
    for row in summary.overview(user, span).rows:
        if row.budget.category.parent_id is None:
            budgets[row.budget.category_id] = row

    elapsed = (today - span.start).days + 1
    for pk in set(before) | set(this_week):
        usual = (max(before.get(pk, ZERO), ZERO) / max(len(weeks), 1)).quantize(CENT)
        spent = max(this_week.get(pk, ZERO), ZERO)
        row = budgets.get(pk)
        budget = row.available if row else None
        if budget is None and not usual:
            continue
        reference = min(usual, budget) if budget is not None and usual else (budget or usual)
        over_pace = budget is not None and spent > budget * elapsed / span.days
        result.caps.append(
            Cap(categories[pk], usual, row, spent, _cap(reference, spent), over_pace)
        )
    result.caps.sort(key=lambda cap: (-cap.saves, cap.category.name.casefold()))
    del result.caps[MAX_CATEGORIES:]
    return result
