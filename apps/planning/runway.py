"""Runway: at current spending, how long liquid savings last, with the income that's planned.

Liquid savings are the cash accounts (chequing, savings, other) counted in net worth, at their
newest balance valued today (`banking.networth.summary`), less what's owed on credit cards.
Investments aren't liquid: TFSA and non-registered accounts give a second figure ("counting
investments too"); FHSA and RRSP never count (withdrawals are taxed or restricted). Lines of
credit and loans aren't subtracted, since their payments are part of spending.

Current spending is the average monthly net spending (counted as budgets and charts count it:
expense rows in CAD, USD converted, but one-off spending left out unless the page includes it)
over the last `months` full calendar months, leaving out
any month the user's transactions don't cover (within a week at either end), so a statement
history that starts in August doesn't average in an empty July.

The projection runs from tomorrow: each month adds the planned income periods (gross pay after
its estimated deductions, as the monthly plan counts it) and takes away the average spending;
this month counts only income paid after today and spending for the days after today.
Recurring expenses and budgets aren't added, because the spending average already holds what's
paid now. Within a month the balance falls evenly, so the runway ends on the day it reaches
zero; past HORIZON_MONTHS it "lasts". Everything is Decimal, in Python."""

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal

from apps.banking import networth
from apps.banking.models import AccountGroup, AccountType
from apps.budgets.periods import Period, Span
from apps.insights import charts
from apps.transactions.coverage import START_BY, covers
from apps.transactions.models import Transaction
from apps.transactions.oneoffs import LeftOut, OneOffs

from .models import Basis
from .plan import Planner

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
TENTH = Decimal("0.1")
TRAILING_MONTHS = (3, 6, 12)
DEFAULT_TRAILING = 3
HORIZON_MONTHS = 60
# A month counts when the transactions cover its start (`transactions.coverage`) and reach
# this many days from its end.
COVER_DAYS = START_BY[Period.MONTHLY]
DAYS_PER_MONTH = Decimal(365) / 12
TABLE_MONTHS = 12
INVESTMENT_TYPES = (AccountType.TFSA, AccountType.NON_REGISTERED)


def _cents(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class Funds:
    """What the runway starts from, in CAD (AccountLines from networth.summary)."""

    cash: list = field(default_factory=list)
    cards: list = field(default_factory=list)
    investments: list = field(default_factory=list)
    unconverted: int = 0  # USD balances with no rate yet, left out
    no_balance: int = 0  # counted accounts with no balance yet

    @property
    def cash_total(self):
        return sum((line.cad for line in self.cash), ZERO)

    @property
    def cards_owed(self):
        return sum((line.cad for line in self.cards), ZERO)

    @property
    def liquid(self):
        return self.cash_total - self.cards_owed

    @property
    def cards_outweigh_cash(self):
        """Whether cards are why nothing is left; not when the cash is overdrawn itself."""
        return self.cash_total >= ZERO and self.cards_owed > self.cash_total

    @property
    def investments_total(self):
        return sum((line.cad for line in self.investments), ZERO)

    @property
    def has_accounts(self):
        return bool(self.cash or self.cards or self.investments)


@dataclass
class Spending:
    """Net spending in each counted month, oldest first, and their average."""

    asked: int  # months asked for
    spans: list = field(default_factory=list)
    amounts: list = field(default_factory=list)
    income: list = field(default_factory=list)  # what came in, the same months
    unconverted: int = 0
    newest: object = None  # the newest transaction's date
    # The one-offs in the counted months: left out of the amounts, or counted with include.
    one_offs: LeftOut = field(default_factory=LeftOut)

    @property
    def rows(self):
        return list(zip(self.spans, self.amounts, strict=True))

    @property
    def average(self):
        return self._average(self.amounts)

    @property
    def average_income(self):
        return self._average(self.income)

    def _average(self, amounts):
        return _cents(sum(amounts, ZERO) / len(amounts)) if amounts else None


@dataclass
class Segment:
    """One month of the projection (this month from tomorrow)."""

    span: Span
    first: object  # the first day it counts
    income: Decimal
    spending: Decimal

    @property
    def days(self):
        return (self.span.end - self.first).days + 1


@dataclass
class Outcome:
    """How long a starting balance lasts. `months` is None when it lasts past the horizon."""

    start: Decimal
    months: Decimal | None
    runs_out: object = None  # the day the balance reaches zero

    @property
    def lasts(self):
        return self.months is None


@dataclass
class ProjectedMonth:
    segment: Segment
    balance: Decimal  # at the end of the month


@dataclass
class Runway:
    today: object
    funds: Funds
    spending: Spending
    segments: list = field(default_factory=list)
    with_income: Outcome | None = None
    no_income: Outcome | None = None
    with_investments: Outcome | None = None
    months: list = field(default_factory=list)  # ProjectedMonth with planned income

    @property
    def ready(self):
        return self.with_income is not None

    @property
    def horizon_months(self):
        return HORIZON_MONTHS

    @property
    def planned_income(self):
        """Planned income over the months the table shows."""
        return sum((month.segment.income for month in self.table), ZERO)

    @property
    def table(self):
        """The projection's first TABLE_MONTHS months, or up to the month it runs out."""
        shown = self.months[:TABLE_MONTHS]
        if self.with_income and self.with_income.runs_out:
            shown = [m for m in shown if m.segment.first <= self.with_income.runs_out]
        return shown

    @property
    def income_covers_spending(self):
        """Planned income meets average spending in every month of the horizon."""
        return all(seg.income >= seg.spending for seg in self.segments)


def funds(user, today):
    found = Funds()
    summary = networth.summary(user, today)
    found.unconverted = summary.unconverted
    for group in summary.groups:
        for line in group.accounts:
            account = line.account
            if group.group == AccountGroup.CASH:
                bucket = found.cash
            elif account.type == AccountType.CREDIT_CARD:
                bucket = found.cards
            elif account.type in INVESTMENT_TYPES:
                bucket = found.investments
            else:
                continue
            if line.balance is None:
                found.no_balance += 1
            elif line.cad is not None:
                bucket.append(line)
    return found


def spending(user, today, months=DEFAULT_TRAILING, include_one_offs=False):
    """Average net spending over the last `months` full months the transactions cover, one-off
    spending (`transactions.oneoffs`) left out unless `include_one_offs`."""
    result = Spending(months, one_offs=LeftOut(include=include_one_offs))
    dates = Transaction.objects.for_user(user).order_by("date").values_list("date", flat=True)
    first = dates.first()
    if first is None:
        return result
    result.newest = dates.last()
    last_full = Span.containing(Period.MONTHLY, today).previous()
    start = charts.months_ending(last_full, months)[0].start
    found = OneOffs.for_user(user, start, last_full.end)
    excluded = found.left_out(include=include_one_offs).excluded
    history = charts.income_vs_expenses(user, last_full, months, exclude=excluded)
    result.unconverted = history.unconverted
    cover = timedelta(days=COVER_DAYS - 1)
    for span, amount, income in zip(history.spans, history.expenses, history.income, strict=True):
        if covers(first, span) and result.newest >= span.end - cover:
            result.spans.append(span)
            result.amounts.append(amount)
            result.income.append(income)
    if result.spans:
        result.one_offs = found.left_out(
            result.spans[0].start, result.spans[-1].end, include_one_offs
        )
    return result


def _segments(user, today, monthly_spending):
    planner = Planner(user)
    month = Span.containing(Period.MONTHLY, today)
    segments = []
    first = today + timedelta(days=1)
    while len(segments) < HORIZON_MONTHS:
        if first <= month.end:
            income = ZERO
            for item in planner.incomes:
                payments = len(item.payment_dates(first, month.end))
                if payments:
                    total = item.amount * payments
                    if item.basis == Basis.GROSS:
                        total = planner.net_pay.net_of(total, month.start.year)
                    income += total
            days = (month.end - first).days + 1
            spent = _cents(monthly_spending * days / month.days)
            segments.append(Segment(month, first, income, spent))
        month = month.next()
        first = month.start
    return segments


def outcome(start, segments, today, income=True):
    """When `start` runs out over `segments` (with or without their income), and the balance
    at the end of each month."""
    balance, months = start, []
    result = None
    if start <= 0:
        result = Outcome(start, Decimal("0.0"), today)
    for segment in segments:
        change = (segment.income if income else ZERO) - segment.spending
        after = balance + change
        if result is None and after < 0:
            share = balance / -change  # how far into the month the balance lasts
            day = segment.first + timedelta(
                days=int((share * segment.days).to_integral_value(ROUND_FLOOR))
            )
            day = min(day, segment.span.end)
            months_left = (Decimal((day - today).days) / DAYS_PER_MONTH).quantize(
                TENTH, rounding=ROUND_HALF_UP
            )
            result = Outcome(start, months_left, day)
        balance = after
        months.append(ProjectedMonth(segment, balance))
    return result or Outcome(start, None), months


def runway(user, today, months=DEFAULT_TRAILING, include_one_offs=False):
    """The runway on `today`, averaging spending over the last `months` full months (one-offs
    left out unless `include_one_offs`)."""
    if months not in TRAILING_MONTHS:
        months = DEFAULT_TRAILING
    result = Runway(today, funds(user, today), spending(user, today, months, include_one_offs))
    average = result.spending.average
    if average is None or not result.funds.has_accounts:
        return result
    result.segments = _segments(user, today, max(average, ZERO))
    liquid = result.funds.liquid
    result.with_income, result.months = outcome(liquid, result.segments, today)
    result.no_income, _ = outcome(liquid, result.segments, today, income=False)
    if result.funds.investments:
        result.with_investments, _ = outcome(
            liquid + result.funds.investments_total, result.segments, today
        )
    return result
