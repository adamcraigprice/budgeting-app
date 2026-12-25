"""The numbers behind the dashboard charts, in CAD: a USD row counts at the Bank of Canada rate on
its date (`core.fx`), and one with no rate yet is left out and counted so the page can say so.

Spending is counted as on the budgets page: expense-kind rows, money out minus refunds, with a
subcategory rolled into its parent. Income is income-kind rows. Transfers and investment rows
count in neither. All sums are Decimal, in Python; the browser only draws them."""

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlencode

from django.urls import reverse

from apps.budgets.periods import Period, Span
from apps.core import fx
from apps.core.money import Currency
from apps.transactions.forms import UNCATEGORIZED
from apps.transactions.models import Category, Transaction, TransactionKind

ZERO = Decimal("0.00")
MONTHS = 12  # months in the over-time charts, ending with the selected month
TOP_CATEGORIES = 8  # categories drawn on their own over time; the rest are grouped together
# Not "Other": that's one of the default categories.
OTHER_NAME = "Everything else"

# Colour keys for the two groups that aren't a category (category colours are palette names).
UNCATEGORIZED_COLOR = "none"
OTHER_COLOR = "other"


@dataclass(frozen=True)
class Group:
    """A top-level category, or every uncategorized row (key "none")."""

    key: str
    name: str
    color: str


UNCATEGORIZED_GROUP = Group(UNCATEGORIZED, "Uncategorized", UNCATEGORIZED_COLOR)


@dataclass
class Slice:
    name: str
    color: str
    amount: Decimal
    share: Decimal | None  # percent of the slices together, one decimal place
    url: str  # the transactions behind it


@dataclass
class CategoryBreakdown:
    """Spending by top-level category in one month (the donut)."""

    span: Span
    slices: list = field(default_factory=list)
    # The categories with more refunds than spending: not drawn, amounts below zero.
    refunded: list = field(default_factory=list)
    total: Decimal = ZERO  # net of those refunds, the month's spending on every other page
    unconverted: int = 0

    @property
    def drawn(self):
        """What the slices add up to."""
        return sum((part.amount for part in self.slices), ZERO)


@dataclass
class Series:
    name: str
    color: str
    amounts: list


@dataclass
class SpendingOverTime:
    spans: list
    series: list = field(default_factory=list)
    unconverted: int = 0


@dataclass
class IncomeExpenses:
    spans: list
    income: list = field(default_factory=list)
    expenses: list = field(default_factory=list)
    unconverted: int = 0

    @property
    def has_data(self):
        return any(self.income) or any(self.expenses)

    @property
    def net(self):
        return [income - spent for income, spent in zip(self.income, self.expenses, strict=True)]


def month_containing(day):
    return Span.containing(Period.MONTHLY, day)


def months_ending(span, count=MONTHS):
    """The `count` calendar months ending with `span`, oldest first."""
    spans = [span]
    while len(spans) < count:
        spans.insert(0, spans[0].previous())
    return spans


def category_breakdown(user, span):
    """Each top-level category's net spending in the month, largest first. A category whose
    refunds outweigh its spending this month has nothing to draw, so it's kept apart; the total
    counts it all the same."""
    groups = _groups(user)
    result = CategoryBreakdown(span)
    by_group = defaultdict(lambda: ZERO)
    for _day, amount, group in _rows(user, TransactionKind.EXPENSE, span, span, groups, result):
        by_group[group] -= amount
    result.total = sum(by_group.values(), ZERO)
    drawn = sum((amount for amount in by_group.values() if amount > 0), ZERO)
    for group, amount in sorted(by_group.items(), key=lambda item: (-item[1], item[0].name)):
        part = Slice(group.name, group.color, amount, None, _transactions_url(group, span))
        if amount > 0:
            part.share = (amount * 100 / drawn).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            result.slices.append(part)
        elif amount < 0:
            result.refunded.append(part)
    return result


def spending_in(user, span, categories):
    """The period's net spending in `categories` (ids) together: a row counts once, whichever of
    them it's in."""
    wanted = {pk: pk for pk in categories}
    rows = _rows(user, TransactionKind.EXPENSE, span, span, wanted, CategoryBreakdown(span))
    return -sum((amount for _day, amount, found in rows if found in wanted), ZERO)


def spending_over_time(user, span, count=MONTHS):
    """Monthly net spending for the `count` months ending with `span`: the TOP_CATEGORIES
    groups with the most spending over the whole range, then the rest as OTHER_NAME."""
    spans = months_ending(span, count)
    groups = _groups(user)
    result = SpendingOverTime(spans)
    index = {s.start: i for i, s in enumerate(spans)}
    by_group = defaultdict(lambda: [ZERO] * len(spans))
    rows = _rows(user, TransactionKind.EXPENSE, spans[0], spans[-1], groups, result)
    for day, amount, group in rows:
        by_group[group][index[day.replace(day=1)]] -= amount

    ranked = sorted(by_group.items(), key=lambda item: (-sum(item[1]), item[0].name))
    top = [(group, amounts) for group, amounts in ranked if sum(amounts) > 0][:TOP_CATEGORIES]
    for group, amounts in top:
        result.series.append(Series(group.name, group.color, amounts))
    drawn = {group for group, _amounts in top}
    rest = [amounts for group, amounts in ranked if group not in drawn]
    if rest:
        other = [sum(month, ZERO) for month in zip(*rest, strict=True)]
        result.series.append(Series(OTHER_NAME, OTHER_COLOR, other))
    return result


def income_vs_expenses(user, span, count=MONTHS, exclude=None):
    """Monthly income (net of reversals) and net spending for the `count` months ending with
    `span`. Forecasts pass `exclude` (transaction ids: the one-offs they leave out); charts
    and actual totals don't."""
    spans = months_ending(span, count)
    result = IncomeExpenses(spans, income=[ZERO] * len(spans), expenses=[ZERO] * len(spans))
    index = {s.start: i for i, s in enumerate(spans)}
    for day, amount, _group in _rows(user, TransactionKind.INCOME, spans[0], spans[-1], {}, result):
        result.income[index[day.replace(day=1)]] += amount
    for day, amount, _group in _rows(
        user, TransactionKind.EXPENSE, spans[0], spans[-1], {}, result, exclude
    ):
        result.expenses[index[day.replace(day=1)]] -= amount
    return result


def _groups(user):
    """Category id -> its top-level Group (a subcategory maps to its parent)."""
    categories = {c.pk: c for c in Category.objects.for_user(user)}
    groups = {}
    for pk, category in categories.items():
        top = categories.get(category.parent_id, category)
        groups[pk] = Group(str(top.pk), top.name, top.color)
    return groups


def _rows(user, kind, first, last, groups, result, exclude=None):
    """(date, CAD amount, Group) for the user's rows of `kind` from `first` to `last` (spans),
    counting rows with no exchange rate in `result.unconverted`. Rows whose id is in `exclude`
    are skipped."""
    rows = list(
        Transaction.objects.for_user(user)
        .filter(kind=kind, date__gte=first.start, date__lte=last.end)
        .values_list("pk", "date", "amount", "currency", "category_id")
    )
    rates = fx.rates_for(row[1] for row in rows if row[3] != Currency.CAD)
    for pk, day, amount, currency, category_id in rows:
        if exclude and pk in exclude:
            continue
        cad = rates.to_cad(amount, currency, day)
        if cad is None:
            result.unconverted += 1
            continue
        yield day, cad, groups.get(category_id, UNCATEGORIZED_GROUP)


def _transactions_url(group, span):
    query = urlencode(
        {
            "category": group.key,
            "kind": TransactionKind.EXPENSE,
            "start": span.start.isoformat(),
            "end": span.end.isoformat(),
        }
    )
    return f"{reverse('transaction_list')}?{query}"
