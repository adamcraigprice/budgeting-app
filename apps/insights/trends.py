"""The numbers behind the Trends page, counted as charts.py counts them (net expense rows in CAD,
USD at the Bank of Canada rate on its date, rows with no rate left out and counted, subcategories
rolled into their parent). All sums are Decimal, in Python; the browser only draws them.

- `month_over_month`: each top-level category this month against last month.
- `week_over_week`: total spending in the WEEKS Monday-to-Sunday weeks ending with the month's
  last week (or this week, for the current month).
- `savings_rate`: (income - spending) / income for the 12 months ending with the month, None
  for a month with no income.
- `top_merchants`: the TOP_MERCHANTS merchants with the most net spending in the month, with
  how many purchases.
- `heatmap`: the month as a Monday-first calendar, each day shaded by its spending's rank among
  the month's spending days.
- `streaks`: no-spend days (no money out on an expense row) and days without dining out (the
  category named "Dining" and its subcategories, found by name) in the month.
- `projection`: this month's spending so far, plus recurring expenses still due, plus the
  everyday pace (trailing PACE_MONTHS full months' spending, recurring charges and one-offs
  left out, per day) for the days left; set against the monthly plan's spending. With less
  than PACE_MIN_DAYS of transactions there is no pace, so no projection (`ready`).

Averages and comparisons count only months and weeks the transactions cover
(`transactions.coverage`)."""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlencode

from django.urls import reverse

from apps.ai.words import money
from apps.budgets.periods import CENT, Period, Span
from apps.core import dates, fx
from apps.core.money import Currency
from apps.planning.models import RecurringExpense
from apps.planning.plan import Planner
from apps.planning.recurring import expense_keys
from apps.transactions.coverage import covers, first_transaction_date
from apps.transactions.models import Category, Transaction, TransactionKind
from apps.transactions.oneoffs import LeftOut, OneOffs
from apps.transactions.search import exactly

from . import charts
from .charts import OTHER_COLOR, OTHER_NAME, TOP_CATEGORIES, UNCATEGORIZED_GROUP, ZERO

WEEKS = 12
TOP_MERCHANTS = 10
PACE_MONTHS = 3
PACE_MIN_DAYS = 28
# A recurring expense's charge that posts up to this many days before its planned date is
# that payment, so it isn't still due.
EARLY_DAYS = 7
DINING = "dining"
HEAT_LEVELS = 4  # shades for a day with spending; 0 is a day with none


def _cents(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _percent(part, whole):
    return (part * 100 / whole).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Row:
    """One expense row in CAD: money out is positive, a refund negative."""

    day: object
    spent: Decimal
    category_id: object
    merchant_key: str
    merchant_name: str
    pk: object = None  # the transaction's id


@dataclass
class Rows:
    rows: list = field(default_factory=list)
    unconverted: int = 0


def expense_rows(user, first, last, exclude=None):
    """The user's expense rows dated `first` to `last` (days), in CAD. Forecasts pass
    `exclude` (transaction ids: the one-offs they leave out); charts and actual totals don't."""
    found = list(
        Transaction.objects.for_user(user)
        .filter(kind=TransactionKind.EXPENSE, date__gte=first, date__lte=last)
        .order_by("date", "created_at")
        .values_list(
            "pk", "date", "amount", "currency", "category_id", "merchant_key", "merchant_name"
        )
    )
    rates = fx.rates_for(row[1] for row in found if row[3] != Currency.CAD)
    result = Rows()
    for pk, day, amount, currency, category_id, key, name in found:
        if exclude and pk in exclude:
            continue
        cad = rates.to_cad(amount, currency, day)
        if cad is None:
            result.unconverted += 1
        else:
            result.rows.append(Row(day, -cad, category_id, key, name, pk))
    return result


# Month over month


@dataclass
class Change:
    name: str
    color: str
    this_month: Decimal
    last_month: Decimal

    @property
    def change(self):
        return self.this_month - self.last_month

    @property
    def difference(self):
        return abs(self.change)

    @property
    def change_share(self):
        """The change as a percent of last month, None when last month had none."""
        return _percent(self.difference, self.last_month) if self.last_month > 0 else None


@dataclass
class MonthOverMonth:
    span: Span
    previous: Span
    rows: list = field(default_factory=list)  # Change, most this month first
    # The categories with nothing to draw: more refunds than spending in one month, and no
    # spending in the other. The totals count them.
    refunded: list = field(default_factory=list)
    this_total: Decimal = ZERO
    last_total: Decimal = ZERO
    unconverted: int = 0
    first: object = None  # the user's first transaction's date

    @property
    def comparable(self):
        """Whether the transactions cover last month, so a change on it means something."""
        return covers(self.first, self.previous)

    @property
    def table(self):
        """Every category, so the rows add up to the totals."""
        return self.rows + self.refunded

    @property
    def total(self):
        return Change("Total", OTHER_COLOR, self.this_total, self.last_total)


def month_over_month(user, span):
    previous = span.previous()
    found = expense_rows(user, previous.start, span.end)
    groups = charts._groups(user)
    by_group = defaultdict(lambda: [ZERO, ZERO])
    for row in found.rows:
        group = groups.get(row.category_id, UNCATEGORIZED_GROUP)
        by_group[group][0 if row.day in span else 1] += row.spent
    ranked = sorted(
        ((g, this, last) for g, (this, last) in by_group.items() if this > 0 or last > 0),
        key=lambda item: (-item[1], -item[2], item[0].name),
    )
    result = MonthOverMonth(
        span,
        previous,
        refunded=[
            Change(g.name, g.color, this, last)
            for g, (this, last) in sorted(by_group.items(), key=lambda item: item[0].name)
            if max(this, last) <= 0 and (this or last)
        ],
        this_total=sum((this for this, _last in by_group.values()), ZERO),
        last_total=sum((last for _this, last in by_group.values()), ZERO),
        unconverted=found.unconverted,
        first=first_transaction_date(user),
    )
    for group, this, last in ranked[:TOP_CATEGORIES]:
        result.rows.append(Change(group.name, group.color, this, last))
    rest = ranked[TOP_CATEGORIES:]
    if rest:
        result.rows.append(
            Change(
                OTHER_NAME,
                OTHER_COLOR,
                sum((this for _g, this, _l in rest), ZERO),
                sum((last for _g, _t, last in rest), ZERO),
            )
        )
    return result


# Week over week


@dataclass
class WeekOverWeek:
    spans: list  # weekly Spans, oldest first
    amounts: list = field(default_factory=list)
    unconverted: int = 0
    partial: bool = False  # the last week hasn't ended yet
    first: object = None  # the user's first transaction's date

    @property
    def has_data(self):
        return any(self.amounts)

    @property
    def labels(self):
        return [dates.month_day(span.start) for span in self.spans]

    @property
    def average(self):
        """The average of the full weeks the transactions cover, None with none yet."""
        weeks = list(zip(self.spans, self.amounts, strict=True))
        full = [
            amount
            for span, amount in (weeks[:-1] if self.partial else weeks)
            if covers(self.first, span)
        ]
        return _cents(sum(full, ZERO) / len(full)) if full else None


def week_over_week(user, span, today, count=WEEKS):
    last = Span.containing(Period.WEEKLY, min(span.end, today))
    spans = [last]
    while len(spans) < count:
        spans.insert(0, spans[0].previous())
    found = expense_rows(user, spans[0].start, spans[-1].end)
    result = WeekOverWeek(
        spans,
        [ZERO] * count,
        found.unconverted,
        partial=today < last.end,
        first=first_transaction_date(user),
    )
    index = {s.start: i for i, s in enumerate(spans)}
    for row in found.rows:
        result.amounts[index[row.day - timedelta(days=row.day.weekday())]] += row.spent
    return result


# Savings rate


@dataclass
class SavingsRate:
    spans: list
    income: list
    expenses: list
    saved: list
    # Percent to one decimal place, None with no income or in a month the transactions only cover
    # the end of (`transactions.coverage`).
    rates: list
    unconverted: int = 0
    first: object = None  # the user's first transaction's date

    @property
    def has_data(self):
        return any(rate is not None for rate in self.rates)

    @property
    def not_covered(self):
        """The month left without a rate because the transactions start partway through it."""
        for span, income in zip(self.spans, self.income, strict=True):
            if income > 0 and not covers(self.first, span):
                return span
        return None

    @property
    def rows(self):
        columns = (self.spans, self.income, self.expenses, self.saved, self.rates)
        return list(zip(*columns, strict=True))

    @property
    def overall(self):
        """Over every month that has a rate."""
        counted = [r is not None for r in self.rates]
        income = sum((i for i, c in zip(self.income, counted, strict=True) if c), ZERO)
        saved = sum((s for s, c in zip(self.saved, counted, strict=True) if c), ZERO)
        return _percent(saved, income) if income > 0 else None


def savings_rate(user, span):
    history = charts.income_vs_expenses(user, span)
    first = first_transaction_date(user)
    rates = [
        _percent(net, income) if income > 0 and covers(first, month) else None
        for month, income, net in zip(history.spans, history.income, history.net, strict=True)
    ]
    return SavingsRate(
        history.spans,
        history.income,
        history.expenses,
        history.net,
        rates,
        history.unconverted,
        first,
    )


# Top merchants


@dataclass
class Merchant:
    name: str
    amount: Decimal
    purchases: int
    share: Decimal  # percent of the month's spending
    url: str
    newest: object = None  # the id of its newest transaction


@dataclass
class TopMerchants:
    span: Span
    merchants: list = field(default_factory=list)
    total: Decimal = ZERO  # the month's spending, every merchant
    unconverted: int = 0


def _in(rows, categories):
    """The rows in any of `categories` (ids), or all of them for None."""
    return [row for row in rows if categories is None or row.category_id in categories]


def biggest_purchases(user, span, count, categories=None):
    """The `count` largest single expense rows of the span, largest first (`Row`s)."""
    rows = _in(expense_rows(user, span.start, span.end).rows, categories)
    return sorted((r for r in rows if r.spent > 0), key=lambda r: (-r.spent, r.day))[:count]


def top_merchants(user, span, count=TOP_MERCHANTS, categories=None):
    """The merchants with the most net spending in the span, optionally in `categories` (ids)
    only; `total` is then theirs."""
    found = expense_rows(user, span.start, span.end)
    spent = defaultdict(lambda: ZERO)
    purchases = defaultdict(int)
    names, newest = {}, {}
    for row in _in(found.rows, categories):
        newest[row.merchant_key] = row.pk
        spent[row.merchant_key] += row.spent
        names[row.merchant_key] = row.merchant_name.strip()  # the newest spelling
        if row.spent > 0:
            purchases[row.merchant_key] += 1
    result = TopMerchants(span, unconverted=found.unconverted)
    result.total = sum((amount for amount in spent.values() if amount > 0), ZERO)
    ranked = sorted(
        ((key, amount) for key, amount in spent.items() if amount > 0),
        key=lambda item: (-item[1], names[item[0]].casefold()),
    )
    for key, amount in ranked[:count]:
        query = urlencode(
            {
                "q": exactly(names[key]),
                "kind": TransactionKind.EXPENSE,
                "start": span.start.isoformat(),
                "end": span.end.isoformat(),
            }
        )
        result.merchants.append(
            Merchant(
                names[key],
                amount,
                purchases[key],
                _percent(amount, result.total),
                f"{reverse('transaction_list')}?{query}",
                newest[key],
            )
        )
    return result


# Calendar heatmap and streaks


@dataclass
class Day:
    day: object
    spent: Decimal  # net, never below zero
    level: int  # 0 (none) to HEAT_LEVELS
    dined: bool
    future: bool

    @property
    def no_spend(self):
        return not self.future and self.level == 0


@dataclass
class Heatmap:
    span: Span
    weeks: list = field(default_factory=list)  # 7 Days or None (outside the month), Monday first
    highest: Decimal = ZERO
    unconverted: int = 0

    @property
    def days(self):
        return [day for week in self.weeks for day in week if day is not None]

    @property
    def has_data(self):
        return self.highest > 0


def _levels(amounts):
    """Each amount's shade, 1 to HEAT_LEVELS, by its rank among the month's spending days, so
    one big day (rent) doesn't wash the rest out: the lowest quarter is 1, the top quarter 4.
    Equal amounts share a shade."""
    ranked = sorted(amounts)
    count = len(ranked)
    return {
        amount: max(1, -(-(bisect_right(ranked, amount) * HEAT_LEVELS) // count))
        for amount in ranked
    }


def dining_categories(user):
    """The ids of the category named "Dining" (any case) and its subcategories."""
    categories = list(Category.objects.for_user(user).values_list("pk", "parent_id", "name"))
    tops = {pk for pk, _parent, name in categories if name.casefold() == DINING}
    return tops | {pk for pk, parent, _name in categories if parent in tops}


def heatmap(user, span, today):
    found = expense_rows(user, span.start, span.end)
    dining = dining_categories(user)
    spent = defaultdict(lambda: ZERO)
    dined = set()
    for row in found.rows:
        spent[row.day] += row.spent
        if row.spent > 0 and row.category_id in dining:
            dined.add(row.day)
    out = {day for day, amount in spent.items() if amount > 0}
    result = Heatmap(span, unconverted=found.unconverted)
    result.highest = max((spent[day] for day in out), default=ZERO)
    levels = _levels([spent[day] for day in out])
    week = [None] * span.start.weekday()
    for number in range(1, span.days + 1):
        day = span.start.replace(day=number)
        amount = max(spent[day], ZERO)
        # A day with only refunds still had no money out, so it's a no-spend day.
        level = levels[amount] if day in out else 0
        week.append(Day(day, amount, level, day in dined, day > today))
        if len(week) == 7:
            result.weeks.append(week)
            week = []
    if week:
        result.weeks.append(week + [None] * (7 - len(week)))
    return result


@dataclass
class Streaks:
    span: Span
    days_counted: int  # days of the month up to today
    no_spend_days: int
    has_dining: bool  # the user has a Dining category
    dining_days: int
    longest_without_dining: int  # in the month
    days_since_dining: int | None  # as of the month's last counted day; None if never


def streaks(user, span, today):
    """No-spend and dining-out counts for the days of the month up to today."""
    last = min(span.end, today)
    dining = dining_categories(user)
    if last < span.start:
        return Streaks(span, 0, 0, bool(dining), 0, 0, None)
    found = expense_rows(user, span.start, last)
    out = defaultdict(lambda: ZERO)
    for row in found.rows:
        out[row.day] += row.spent
    days = [span.start + timedelta(days=n) for n in range((last - span.start).days + 1)]
    no_spend = sum(1 for day in days if out[day] <= 0)

    dined = {r.day for r in found.rows if r.spent > 0 and r.category_id in dining}
    longest = run = 0
    for day in days:
        run = 0 if day in dined else run + 1
        longest = max(longest, run)
    previous = (
        Transaction.objects.for_user(user)
        .filter(kind=TransactionKind.EXPENSE, amount__lt=0, category_id__in=dining, date__lte=last)
        .order_by("-date")
        .values_list("date", flat=True)
        .first()
    )
    since = (last - previous).days if previous else None
    return Streaks(span, len(days), no_spend, bool(dining), len(dined), longest, since)


# Month-end projection


@dataclass
class Bill:
    expense: RecurringExpense
    day: object
    amount: Decimal


@dataclass
class Projection:
    span: Span
    today: object
    days: list  # each day of the month
    actual: list  # spending to date each day so far (None after today)
    # Projected spending to date from today on (None before today, and throughout until `ready`).
    projected: list
    spent: Decimal = ZERO  # so far this month
    bills: list = field(default_factory=list)  # recurring expenses still due
    pace: Decimal = ZERO  # everyday spending per day
    pace_days: int = 0  # days of history the pace comes from, 0 with too few to have one
    pace_since: object = None  # the pace's first day, when it runs on to today
    planned: Decimal | None = None  # the monthly plan's spending, None with no plan
    unplanned: Decimal = ZERO  # spent so far with no budget or planned bill, once over the plan
    budgeted: list = field(default_factory=list)  # the names of the categories with a budget
    unconverted: int = 0
    one_offs: LeftOut = field(default_factory=LeftOut)  # left out of (or counted in) the pace

    @property
    def is_current(self):
        return self.today in self.span

    @property
    def is_past(self):
        return self.span.end < self.today

    @property
    def has_data(self):
        return bool(self.spent or self.bills or self.pace)

    @property
    def ready(self):
        """Whether there's a pace to project the days left with. Until there is, `total` is only
        what's spent and the bills due, which isn't how the month will end."""
        return bool(self.pace_days or not self.days_left)

    @property
    def days_left(self):
        return (self.span.end - self.today).days if self.is_current else 0

    @property
    def bills_total(self):
        return sum((bill.amount for bill in self.bills), ZERO)

    @property
    def everyday(self):
        return _cents(self.pace * self.days_left)

    @property
    def total(self):
        """Spending at the month's end: projected this month, actual for a past month."""
        return self.spent + self.bills_total + self.everyday

    @property
    def over_plan(self):
        return self.planned is not None and self.total > self.planned

    @property
    def plan_difference(self):
        return abs(self.total - self.planned) if self.planned is not None else None

    @property
    def mostly_unplanned(self):
        """Over the plan because the plan covers less than half of the spending, not because of
        what's in it: one small budget against a whole month. This one place decides it: nothing
        then says "over plan" or warns, and Home's tile and Trends say how much is covered."""
        return self.over_plan and self.unplanned * 2 > self.known

    @property
    def known(self):
        """Spent so far plus the bills still due: the month without a guess at the rest."""
        return _cents(self.spent + self.bills_total)

    @property
    def covered(self):
        """The part of `known` the plan covers, once over the plan. Not the plan's size: a big
        budget with little spent in it covers little."""
        return _cents(self.known - self.unplanned)

    @property
    def covered_words(self):
        """ "$126.73 of the $1,484.81 spent so far"."""
        what = "spent or still due" if self.bills else "spent so far"
        return f"{money(self.covered)} of the {money(self.known)} {what}"

    @property
    def budgeted_words(self):
        """ "only Dining has a budget"."""
        names = self.budgeted
        if not names:
            return "none of your categories has a budget"
        if len(names) == 1:
            return f"only {names[0]} has a budget"
        if len(names) > 3:
            return f"only {len(names)} categories have a budget"
        return f"only {', '.join(names[:-1])} and {names[-1]} have a budget"

    @property
    def labels(self):
        return [str(day.day) for day in self.days]


def _set_pace(result, user, today, bill_keys, include_one_offs=False):
    """Fills in the Projection's everyday spending per day over the PACE_MONTHS full months
    before today's month, from the first transaction on, leaving out recurring expenses'
    charges and, unless `include_one_offs`, one-off spending (`transactions.oneoffs`). With less
    than PACE_MIN_DAYS of history before the month it runs on to today (`pace_since`); with
    less than that altogether there's no pace: a few days say nothing about a usual one."""
    result.one_offs = LeftOut(include=include_one_offs)
    oldest = first_transaction_date(user)
    if oldest is None:
        return
    months = charts.months_ending(result.span.previous(), PACE_MONTHS)
    start, last = max(months[0].start, oldest), months[-1].end
    since = None
    if (last - start).days + 1 < PACE_MIN_DAYS:
        last, since = today, start
    days = (last - start).days + 1
    if days < PACE_MIN_DAYS:
        return
    result.one_offs = OneOffs.for_user(user, start, last).left_out(include=include_one_offs)
    found = expense_rows(user, start, last, exclude=result.one_offs.excluded)
    everyday = sum((r.spent for r in found.rows if r.merchant_key not in bill_keys), ZERO)
    result.pace = _cents(max(everyday, ZERO) / days)
    result.pace_days, result.pace_since = days, since


def _unplanned(user, plan, rows):
    """What `rows` spent outside the month's plan: not in a budget's category (or a subcategory
    of it), nor a charge from one of its bills."""
    budgeted = {line.budget.category_id for line in plan.budgets}
    inside = Category.objects.for_user(user).filter(parent__in=budgeted)
    budgeted |= set(inside.values_list("pk", flat=True))
    bills = {key for line in plan.expenses for key in expense_keys(line.item)}
    return sum(
        (r.spent for r in rows if r.category_id not in budgeted and r.merchant_key not in bills),
        ZERO,
    )


def projection(user, span, today, include_one_offs=False):
    """This month's projection (spent so far is actual; the everyday pace leaves one-offs out
    unless `include_one_offs`), a past month's actual spending, or nothing for a future one."""
    days = [span.start + timedelta(days=n) for n in range(span.days)]
    result = Projection(span, today, days, [None] * span.days, [None] * span.days)
    plan = Planner(user, today=today).month(span.start)
    if plan.total_spending > 0:
        result.planned = plan.total_spending
    if span.start > today:
        return result
    last = min(span.end, today)
    found = expense_rows(user, span.start, last)
    result.unconverted = found.unconverted
    by_day = defaultdict(lambda: ZERO)
    for row in found.rows:
        by_day[row.day] += row.spent
    running = ZERO
    for i, day in enumerate(days):
        if day > last:
            break
        running += by_day[day]
        result.actual[i] = running
    result.spent = running
    if not result.is_current:
        return result

    expenses = list(RecurringExpense.objects.for_user(user))
    keys = {expense.pk: expense_keys(expense) for expense in expenses}
    bill_keys = set().union(*keys.values()) if keys else set()
    charged = defaultdict(list)  # merchant key -> days charged this month
    for row in found.rows:
        if row.spent > 0:
            charged[row.merchant_key].append(row.day)
    for expense in expenses:
        for due in expense.payment_dates(today, span.end):
            early = due - timedelta(days=EARLY_DAYS)
            paid = any(early <= d <= today for k in keys[expense.pk] for d in charged[k])
            if not paid:
                result.bills.append(Bill(expense, due, expense.amount))
    result.bills.sort(key=lambda bill: (bill.day, bill.expense.label.casefold()))
    _set_pace(result, user, today, bill_keys, include_one_offs)
    if result.over_plan:
        result.unplanned = _unplanned(user, plan, found.rows)
        result.budgeted = [line.budget.category.name for line in plan.budgets]
    if not result.ready:
        return result

    due = defaultdict(lambda: ZERO)
    for bill in result.bills:
        due[bill.day] += bill.amount
    path = running + due[today]
    result.projected[days.index(today)] = path
    for i in range(days.index(today) + 1, len(days)):
        path += result.pace + due[days[i]]
        result.projected[i] = path
    return result
