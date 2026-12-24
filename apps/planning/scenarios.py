"""The scenario simulator: "what if I ate out 3 times a week?" as savings over the next 3, 6 or
12 months, computed on the fly (nothing is stored) in Decimal, in Python.

A scenario is a list of levers (`Lever`, at most MAX_LEVERS):
- `set`: spend a set amount a week or a month in a top-level expense category;
- `cut`: cut a category's spending by a percentage;
- `habit`: a habit in a category, times a week x a cost each time (by default the average
  purchase in that category over the months averaged);
- `add_expense` / `one_off` / `cancel_expense`: add a recurring expense, a one-off purchase on a
  date, or stop one of the user's recurring expenses from a date;
- `add_income` / `change_income`: add an income period (a raise can be extra income), or change
  one income period (or all of them) to a new amount, or stop it, from a date and optionally
  until a date (a gap between jobs).

The window is the next `months` full calendar months, from the 1st of next month, and each
month is shown against two baselines side by side:
- recent spending (`Actual`): planned income (as the runway counts it: income periods, gross
  pay after estimated deductions) less the average monthly spending of the last 3 full months
  (`runway.spending`, one-offs left out unless the page includes them); levers change that
  spending (a category lever replaces the category's own average) and the income;
- the monthly plan (`plan.compare` over the same months): category levers become budgets,
  the others unsaved recurring expenses and income periods, as an AI proposal's would.
The change is what the scenario adds to (or takes from) savings each month and in total."""

import copy
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import urlencode

from django.urls import reverse

from apps.budgets.models import Budget
from apps.budgets.periods import Period, Span, convert
from apps.core import dates, fx
from apps.core.money import Currency
from apps.transactions.models import Category, Transaction, TransactionKind

from . import runway
from .models import Basis, IncomeKind, IncomePeriod, RecurringExpense
from .plan import Planner, compare
from .schedule import Frequency, dates_between

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
HORIZONS = (3, 6, 12)
DEFAULT_HORIZON = 6
MAX_LEVERS = 8
TRAILING_MONTHS = runway.DEFAULT_TRAILING
SCENARIO_LABEL = "Scenario"  # the label of the unsaved items a scenario adds


class Kind:
    SET = "set"
    CUT = "cut"
    HABIT = "habit"
    ADD_EXPENSE = "add_expense"
    ONE_OFF = "one_off"
    CANCEL_EXPENSE = "cancel_expense"
    ADD_INCOME = "add_income"
    CHANGE_INCOME = "change_income"

    CHOICES = (
        (SET, "Spend a set amount in a category"),
        (CUT, "Cut a category by a percentage"),
        (HABIT, "A habit: times a week × cost"),
        (ADD_EXPENSE, "Add a recurring expense"),
        (ONE_OFF, "A one-off purchase"),
        (CANCEL_EXPENSE, "Cancel a recurring expense"),
        (ADD_INCOME, "Add income"),
        (CHANGE_INCOME, "Change or stop income"),
    )
    CATEGORY = (SET, CUT, HABIT)


class Per:
    WEEK = "week"
    MONTH = "month"
    CHOICES = ((MONTH, "a month"), (WEEK, "a week"))
    PERIODS = {WEEK: Period.WEEKLY, MONTH: Period.MONTHLY}


# Query-string names of a lever's fields (the Scenarios page's form uses the same names).
FIELDS = (
    "kind",
    "category",
    "amount",
    "per",
    "percent",
    "times",
    "cost",
    "frequency",
    "basis",
    "start",
    "end",
    "expense",
    "income",
)
ALL_INCOME = "all"


class ScenarioError(ValueError):
    """A scenario that can't be worked out (`message` is fit to show)."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def _cents(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class Lever:
    kind: str
    category: Category | None = None
    amount: Decimal | None = None
    per: str = Per.MONTH
    percent: Decimal | None = None
    times: Decimal | None = None
    cost: Decimal | None = None  # a habit's cost each time; None: the category's average
    frequency: str = Frequency.MONTHLY
    basis: str = Basis.NET
    start: date | None = None  # from (or a one-off's date)
    end: date | None = None  # until
    expense: RecurringExpense | None = None
    income: IncomePeriod | None = None  # change_income with None: every income period

    def query(self):
        """This lever's fields as query-string values (only those it uses)."""
        values = {
            "kind": self.kind,
            "category": self.category.pk if self.category else None,
            "amount": self.amount,
            "per": self.per if self.kind == Kind.SET else None,
            "percent": self.percent,
            "times": self.times,
            "cost": self.cost,
            "frequency": self.frequency
            if self.kind in (Kind.ADD_EXPENSE, Kind.ADD_INCOME)
            else None,
            "basis": self.basis if self.kind == Kind.ADD_INCOME else None,
            "start": self.start.isoformat() if self.start else None,
            "end": self.end.isoformat() if self.end else None,
            "expense": self.expense.pk if self.expense else None,
            "income": (
                (self.income.pk if self.income else ALL_INCOME)
                if self.kind == Kind.CHANGE_INCOME
                else None
            ),
        }
        return {name: str(value) for name, value in values.items() if value is not None}


def query(levers, months=DEFAULT_HORIZON):
    """The Scenarios page's query string for these levers ("months=6&l0-kind=habit&...")."""
    params = {"months": str(months)}
    for index, lever in enumerate(levers):
        params.update({f"l{index}-{name}": value for name, value in lever.query().items()})
    return urlencode(params)


def page_url(levers, months=DEFAULT_HORIZON):
    return f"{reverse('scenarios')}?{query(levers, months)}"


def window(today, months=DEFAULT_HORIZON):
    """The next `months` full calendar months, from the 1st of next month."""
    spans = [Span.containing(Period.MONTHLY, today).next()]
    while len(spans) < months:
        spans.append(spans[-1].next())
    return spans


# --- What recent spending says about each category ---


@dataclass
class CategoryStats:
    """A top-level category's spending over the months averaged."""

    total: Decimal = ZERO  # net spending (money out less refunds)
    outflow: Decimal = ZERO  # money out only
    purchases: int = 0  # rows with money out

    def average(self, months):
        return _cents(max(self.total, ZERO) / months) if months else ZERO

    @property
    def average_purchase(self):
        return _cents(self.outflow / self.purchases) if self.purchases else None


def category_stats(user, spans, exclude=None):
    """Top-level category id -> CategoryStats over `spans` (expense rows in CAD, USD at the
    row's date; a subcategory counts in its parent), skipping the rows whose id is in `exclude`
    (the one-offs the average leaves out)."""
    stats = defaultdict(CategoryStats)
    if not spans:
        return stats
    parents = dict(Category.objects.for_user(user).values_list("pk", "parent_id"))
    starts = {span.start for span in spans}
    rows = list(
        Transaction.objects.for_user(user)
        .filter(
            kind=TransactionKind.EXPENSE,
            date__gte=spans[0].start,
            date__lte=spans[-1].end,
            category__isnull=False,
        )
        .values_list("pk", "date", "amount", "currency", "category_id")
    )
    rates = fx.rates_for(row[1] for row in rows if row[3] != Currency.CAD)
    for pk, day, amount, currency, category_id in rows:
        if day.replace(day=1) not in starts or (exclude and pk in exclude):
            continue
        cad = rates.to_cad(amount, currency, day)
        if cad is None:
            continue
        found = stats[parents.get(category_id) or category_id]
        found.total -= cad
        if cad < 0:
            found.outflow -= cad
            found.purchases += 1
    return stats


# --- The result ---


@dataclass
class Actual:
    """One month against recent spending."""

    income_before: Decimal
    income_after: Decimal
    spending_before: Decimal
    spending_after: Decimal

    @property
    def before(self):
        return self.income_before - self.spending_before

    @property
    def after(self):
        return self.income_after - self.spending_after

    @property
    def change(self):
        return self.after - self.before


@dataclass
class Month:
    span: Span
    actual: Actual | None  # None without a full month of recent spending
    plan: object  # plan.MonthChange: left over as planned now and with the scenario


@dataclass
class Described:
    lever: Lever
    text: str  # for the page (may name the user's own items)
    ai_text: str  # for the AI (category names and amounts only)


@dataclass
class Result:
    today: date
    months: int
    levers: list
    described: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    spending: object = None  # runway.Spending: the months averaged
    notes: list = field(default_factory=list)

    @property
    def first(self):
        return self.rows[0].span

    @property
    def last(self):
        return self.rows[-1].span

    @property
    def actual_ready(self):
        return all(row.actual is not None for row in self.rows)

    def _total(self, part, name):
        if part == "actual" and not self.actual_ready:
            return None
        return sum((getattr(getattr(row, part), name) for row in self.rows), ZERO)

    @property
    def actual_before(self):
        return self._total("actual", "before")

    @property
    def actual_after(self):
        return self._total("actual", "after")

    @property
    def actual_change(self):
        return self._total("actual", "change")

    @property
    def plan_before(self):
        return self._total("plan", "before")

    @property
    def plan_after(self):
        return self._total("plan", "after")

    @property
    def plan_change(self):
        return self._total("plan", "change")

    @property
    def averaged_label(self):
        """The months recent spending averages ("July 2026 to September 2026"), or ""."""
        spans = self.spending.spans if self.spending else []
        if not spans:
            return ""
        if len(spans) == 1:
            return spans[0].label
        return f"{spans[0].label} to {spans[-1].label}"

    @property
    def average_spending(self):
        return self.spending.average if self.spending else None


# --- Working it out ---


def _money(amount):
    return f"${amount:,.2f}"


def _copy(item, **changes):
    found = copy.copy(item)
    for name, value in changes.items():
        setattr(found, name, value)
    return found


def _new(item, **changes):
    """A new unsaved item like `item` (a fresh key, so the plan counts it alongside)."""
    return _copy(item, id=uuid.uuid4(), **changes)


def _first_payment(item, start, end):
    found = dates_between(item.frequency, item.start_date, item.end_date, start, end)
    return found[0] if found else None


def _min_end(*days):
    known = [day for day in days if day is not None]
    return min(known) if known else None


def _stop(item, start):
    """`item` (saved) as if it ended the day before `start`."""
    return _copy(item, end_date=_min_end(item.end_date, start - timedelta(days=1)))


def _change_income(item, amount, start, end, horizon_end):
    """An income period paid `amount` (None: nothing) from `start` until `end` (None: for good)
    and as before outside those dates: the saved one cut short, plus unsaved ones for the new
    amount and for what resumes after `end`. Paydays keep the old schedule."""
    pieces = [_stop(item, start)]
    if amount:
        stop = _min_end(end, item.end_date)
        first = _first_payment(item, start, stop or horizon_end)
        if first is not None:
            pieces.append(_new(item, amount=amount, start_date=first, end_date=stop))
    if end is not None and (item.end_date is None or item.end_date > end):
        after = end + timedelta(days=1)
        first = _first_payment(item, after, item.end_date or horizon_end)
        if first is not None:
            pieces.append(_new(item, start_date=first))
    return pieces


class _Builder:
    def __init__(self, user, today, months, include_one_offs=False):
        self.user = user
        self.today = today
        self.months = months
        self.spans = window(today, months)
        self.first, self.last = self.spans[0].start, self.spans[-1].end
        self.spending = runway.spending(user, today, TRAILING_MONTHS, include_one_offs)
        self.counted = len(self.spending.spans)
        self.stats = category_stats(
            user, self.spending.spans, exclude=self.spending.one_offs.excluded
        )
        self.budgets = {b.category_id: b for b in Budget.objects.for_user(user)}
        self.changes = []  # unsaved or edited items for the planners
        self.category_deltas = []  # (category, monthly amount per span or a cut share)
        self.notes = []

    def average(self, category):
        return self.stats[category.pk].average(self.counted)

    def _budget(self, category, amount, period):
        existing = self.budgets.get(category.pk)
        if existing is not None and (existing.end_date is None or existing.end_date >= self.first):
            budget = _copy(existing, amount=amount, period=period)
        else:
            budget = Budget(
                user=self.user,
                category=category,
                amount=amount,
                period=period,
                start_date=self.first,
            )
        self.changes.append(budget)

    def lever(self, lever):
        method = getattr(self, f"_{lever.kind}")
        return method(lever)

    def _set(self, lever):
        period = Per.PERIODS[lever.per]
        self._budget(lever.category, lever.amount, period)
        self.category_deltas.append(
            (lever.category, lambda span: convert(lever.amount, period, span))
        )
        text = f"{lever.category.name}: {_money(lever.amount)} {dict(Per.CHOICES)[lever.per]}"
        return text, text

    def _cut(self, lever):
        share = lever.percent / 100
        average = self.average(lever.category)
        existing = self.budgets.get(lever.category.pk)
        if existing is not None and (existing.end_date is None or existing.end_date >= self.first):
            self.changes.append(_copy(existing, amount=_cents(existing.amount * (1 - share))))
        else:
            self.notes.append(
                f"{lever.category.name} has no budget in the monthly plan, so cutting it doesn't "
                "change the plan's numbers."
            )
        self.category_deltas.append((lever.category, lambda span: _cents(average * (1 - share))))
        text = f"{lever.category.name}: cut by {lever.percent.normalize():f}%"
        return text, text

    def _habit(self, lever):
        cost = lever.cost
        defaulted = cost is None
        if defaulted:
            cost = self.stats[lever.category.pk].average_purchase
            if cost is None:
                raise ScenarioError(
                    f"There's no recent {lever.category.name} spending to take an average "
                    "purchase from, so enter a cost each time."
                )
        weekly = _cents(lever.times * cost)
        self._budget(lever.category, weekly, Period.WEEKLY)
        self.category_deltas.append(
            (lever.category, lambda span: convert(weekly, Period.WEEKLY, span))
        )
        times = f"{lever.times.normalize():f} time{'' if lever.times == 1 else 's'} a week"
        text = f"{lever.category.name}: {times} at {_money(cost)} each"
        if defaulted:
            text += f" (your average {lever.category.name} purchase)"
        return text, text

    def _add_expense(self, lever):
        start = lever.start or self.first
        self.changes.append(
            RecurringExpense(
                user=self.user,
                label=SCENARIO_LABEL,
                amount=lever.amount,
                frequency=lever.frequency,
                start_date=start,
                end_date=lever.end,
                category=lever.category,
            )
        )
        frequency = dict(Frequency.choices)[lever.frequency].lower()
        text = f"Add a {_money(lever.amount)} {frequency} expense from {dates.full(start)}"
        if lever.end:
            text += f" until {dates.full(lever.end)}"
        if lever.category:
            text += f" ({lever.category.name})"
        return text, text

    def _one_off(self, lever):
        if not self.first <= lever.start <= self.last:
            raise ScenarioError(
                f"Pick a date for the one-off purchase from {dates.full(self.first)} to "
                f"{dates.full(self.last)}."
            )
        self.changes.append(
            RecurringExpense(
                user=self.user,
                label=SCENARIO_LABEL,
                amount=lever.amount,
                frequency=Frequency.ONCE,
                start_date=lever.start,
                category=lever.category,
            )
        )
        text = f"A one-off {_money(lever.amount)} purchase on {dates.full(lever.start)}"
        if lever.category:
            text += f" ({lever.category.name})"
        return text, text

    def _cancel_expense(self, lever):
        start = max(lever.start or self.first, self.first)
        expense = lever.expense
        self.changes.append(_stop(expense, start))
        if _first_payment(expense, start, self.last) is None:
            # The notes go to the AI too, so they never name the user's own items.
            ends = f" (it ends {dates.full(expense.end_date)})" if expense.end_date else ""
            self.notes.append(
                f"The expense you're cancelling has no payments from {dates.full(start)} to "
                f"{dates.full(self.last)}{ends}, so cancelling it changes nothing."
            )
            averaged = self.spending.spans
            if averaged and _first_payment(expense, averaged[0].start, averaged[-1].end):
                self.notes.append(
                    "Recent spending is an average of past months, so it still counts what you "
                    "paid for that expense then."
                )
        frequency = dict(Frequency.choices)[expense.frequency].lower()
        tail = f"{_money(expense.amount)} {frequency}, from {dates.full(start)}"
        return f"Cancel {expense.label} ({tail})", f"Cancel a recurring expense ({tail})"

    def _add_income(self, lever):
        start = lever.start or self.first
        self.changes.append(
            IncomePeriod(
                user=self.user,
                label=SCENARIO_LABEL,
                amount=lever.amount,
                basis=lever.basis,
                frequency=lever.frequency,
                start_date=start,
                end_date=lever.end,
                kind=IncomeKind.OTHER,
            )
        )
        frequency = dict(Frequency.choices)[lever.frequency].lower()
        basis = "before tax" if lever.basis == Basis.GROSS else "take-home"
        text = f"Add {_money(lever.amount)} {frequency} income ({basis}) from {dates.full(start)}"
        if lever.end:
            text += f" until {dates.full(lever.end)}"
        return text, text

    def _change_income(self, lever):
        start = max(lever.start or self.first, self.first)
        items = (
            [lever.income]
            if lever.income
            else list(IncomePeriod.objects.for_user(self.user).order_by("start_date"))
        )
        if not items:
            raise ScenarioError("There's no income in the plan to change. Add income instead.")
        for item in items:
            self.changes.extend(_change_income(item, lever.amount, start, lever.end, self.last))
        if all(_first_payment(item, start, lever.end or self.last) is None for item in items):
            self.notes.append(
                f"The income you're changing has no payments from {dates.full(start)} to "
                f"{dates.full(lever.end or self.last)}, so this changes nothing."
            )
        until = f" until {dates.full(lever.end)}" if lever.end else ""
        if lever.amount:
            what = f"paid {_money(lever.amount)} each payment"
        else:
            what = "stopped"
        when = f"from {dates.full(start)}{until}"
        if lever.income:
            return f"{lever.income.label}: {what} {when}", f"One income period {what} {when}"
        text = f"All income {what} {when}"
        return text, text

    def category_delta(self, span):
        """The change in a month's spending from the category levers (against recent spending:
        each replaces its category's own average)."""
        total = ZERO
        for category, amount in self.category_deltas:
            total += amount(span) - self.average(category)
        return total


def check(levers):
    """Raises ScenarioError for levers that clash (two on one category, too many)."""
    if not levers:
        raise ScenarioError("Add at least one change to see a scenario.")
    if len(levers) > MAX_LEVERS:
        raise ScenarioError(f"A scenario can have at most {MAX_LEVERS} changes.")
    seen = set()
    for lever in levers:
        if lever.kind in Kind.CATEGORY:
            if lever.category.pk in seen:
                raise ScenarioError(
                    f"{lever.category.name} has two changes. Keep one change per category."
                )
            seen.add(lever.category.pk)


def simulate(user, levers, today, months=DEFAULT_HORIZON, include_one_offs=False):
    """The scenario's month-by-month savings against recent spending (one-offs left out of
    its averages unless `include_one_offs`) and against the plan. Raises ScenarioError when it
    can't be worked out."""
    if months not in HORIZONS:
        months = DEFAULT_HORIZON
    check(levers)
    builder = _Builder(user, today, months, include_one_offs)
    result = Result(today, months, levers, spending=builder.spending)
    for lever in levers:
        text, ai_text = builder.lever(lever)
        result.described.append(Described(lever, text, ai_text))
    before = Planner(user, today=today)
    after = Planner(user, builder.changes, today=today)
    average = builder.spending.average
    comparison = compare(user, builder.changes, today, months, start=builder.first)
    for span, planned in zip(builder.spans, comparison.months, strict=True):
        actual = None
        if average is not None:
            now, then = before.month(span.start), after.month(span.start)
            spending = max(average, ZERO)
            extra = then.total_recurring - now.total_recurring + builder.category_delta(span)
            actual = Actual(now.total_income, then.total_income, spending, spending + extra)
        result.rows.append(Month(span, actual, planned))
    result.notes = builder.notes
    if average is None:
        result.notes.append(
            "Savings against recent spending need a full month of transactions; the plan "
            "comparison still works."
        )
    return result
