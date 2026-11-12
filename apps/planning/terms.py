"""Term mode: a co-op or school term's spending plan, and how far savings carry it.

A term is a date range laid over the plan (models.Term). Its plan counts every planned item by
its own dates, linked to the term or not, the way the monthly plan does: income periods paid in
the term (gross pay after its estimated deductions), recurring expenses paid in it, and the
budgets on top of them, each month's share prorated by the days of that month in the term. A
term under way counts from tomorrow; a past term shows its planned figures only.

What the savings are when a term starts comes from the runway (runway.py): liquid savings today,
run forward at the current spending average with the planned income until the day before the
term. From there the term's own plan takes over: savings rise by what a co-op leaves over and
fall by what a school term is short, evenly within each month, so a school term either finishes
with savings left or runs out on a day. The weekly allowance is what a school term leaves to
spend each week beyond its recurring expenses (savings at the start plus the term's income less
those expenses, over its weeks), to finish the term at $0. Everything is Decimal, in Python."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal

from apps.budgets.periods import Period, Span

from . import runway as runway_module
from .models import Basis, Term, TermKind
from .plan import Planner

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
TENTH = Decimal("0.1")
WEEK = Decimal(7)


def _cents(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


class Status:
    PAST = "past"
    CURRENT = "current"
    UPCOMING = "upcoming"


@dataclass
class TermMonth:
    """The part of one calendar month inside the term (from `first` to `last`)."""

    span: Span
    first: object
    last: object
    income: Decimal = ZERO
    fixed: Decimal = ZERO  # recurring expenses paid
    budgeted: Decimal = ZERO  # budgets on top of them, prorated by days
    balance: Decimal | None = None  # savings at the end of this part, when known

    @property
    def days(self):
        return (self.last - self.first).days + 1

    @property
    def spending(self):
        return self.fixed + self.budgeted

    @property
    def net(self):
        return self.income - self.spending


@dataclass
class ItemLine:
    item: object  # an IncomePeriod or RecurringExpense
    payments: int = 0
    total: Decimal = ZERO  # as entered
    net: Decimal = ZERO  # after estimated deductions for gross income, else the total


@dataclass
class TermPlan:
    term: Term
    status: str
    first: object  # the first day counted
    last: object
    months: list = field(default_factory=list)
    income_lines: list = field(default_factory=list)
    expense_lines: list = field(default_factory=list)
    savings_at_start: Decimal | None = None  # None: no runway yet, a past term or too far off
    runs_out: object = None
    previous_coop: object = None  # the TermPlan of the co-op term just before a school term
    one_offs: object = None  # the runway's LeftOut when the savings at the start use its average

    @property
    def is_school(self):
        return self.term.kind == TermKind.SCHOOL

    @property
    def days(self):
        return (self.last - self.first).days + 1

    @property
    def weeks(self):
        return (Decimal(self.days) / WEEK).quantize(TENTH, rounding=ROUND_HALF_UP)

    @property
    def income(self):
        return sum((month.income for month in self.months), ZERO)

    @property
    def fixed(self):
        return sum((month.fixed for month in self.months), ZERO)

    @property
    def budgeted(self):
        return sum((month.budgeted for month in self.months), ZERO)

    @property
    def spending(self):
        return self.fixed + self.budgeted

    @property
    def left_over(self):
        """What the term adds to savings (negative: what savings must cover)."""
        return self.income - self.spending

    @property
    def shortfall(self):
        return max(-self.left_over, ZERO)

    @property
    def end_balance(self):
        if self.savings_at_start is None:
            return None
        return self.savings_at_start + self.left_over

    @property
    def covered(self):
        """Savings and income carry the whole term (None when savings aren't known)."""
        if self.savings_at_start is None:
            return None
        return self.runs_out is None

    @property
    def weekly_allowance(self):
        """What's left to spend each week beyond recurring expenses, finishing at $0."""
        if self.savings_at_start is None:
            return None
        return _cents((self.savings_at_start + self.income - self.fixed) * WEEK / self.days)

    @property
    def budgeted_per_week(self):
        return _cents(self.budgeted * WEEK / self.days)

    @property
    def linked(self):
        return [line for line in self.income_lines + self.expense_lines if line.item.term_id]


def status_of(term, today):
    if term.end_date <= today:
        return Status.PAST
    if term.start_date <= today:
        return Status.CURRENT
    return Status.UPCOMING


def savings_on(result, day):
    """Projected liquid savings at the end of `day` from a runway result: today's when `day`
    has passed, falling evenly within each projected month; None without a runway or past its
    horizon."""
    if not result.ready:
        return None
    if day <= result.today:
        return result.funds.liquid
    before = result.funds.liquid
    for month in result.months:
        segment = month.segment
        if segment.first <= day <= segment.span.end:
            elapsed = (day - segment.first).days + 1
            change = segment.income - segment.spending
            return _cents(before + change * elapsed / segment.days)
        before = month.balance
    return None


def _months(first, last):
    span = Span.containing(Period.MONTHLY, first)
    while span.start <= last:
        yield span, max(first, span.start), min(last, span.end)
        span = span.next()


def plan_term(term, planner, today, projection=None):
    """A term's plan with `planner` (a Planner for its owner); `projection` is the owner's
    runway result, for the savings when the term starts."""
    status = status_of(term, today)
    first = term.start_date
    if status == Status.CURRENT:
        first = today + timedelta(days=1)
    plan = TermPlan(term, status, first, term.end_date)
    incomes, expenses = defaultdict(lambda: None), defaultdict(lambda: None)
    for span, start, end in _months(first, term.end_date):
        month = TermMonth(span, start, end)
        for items, lines, is_income in (
            (planner.incomes, incomes, True),
            (planner.expenses, expenses, False),
        ):
            for item in items:
                payments = len(item.payment_dates(start, end))
                if not payments:
                    continue
                total = item.amount * payments
                net = total
                if is_income and item.basis == Basis.GROSS:
                    net = planner.net_pay.net_of(total, span.start.year)
                line = lines[item.pk] or ItemLine(item)
                line.payments += payments
                line.total += total
                line.net += net
                lines[item.pk] = line
                if is_income:
                    month.income += net
                else:
                    month.fixed += total
        for budget_line in planner.month(span.start).budgets:
            month.budgeted += _cents(budget_line.extra * month.days / span.days)
        plan.months.append(month)
    plan.income_lines = list(incomes.values())
    plan.expense_lines = list(expenses.values())
    if projection is not None and status != Status.PAST:
        plan.savings_at_start = savings_on(projection, first - timedelta(days=1))
        if plan.savings_at_start is not None and first - timedelta(days=1) > today:
            # Projected forward at the runway's spending average, so its one-offs matter.
            plan.one_offs = projection.spending.one_offs
    if plan.savings_at_start is not None:
        balance = plan.savings_at_start
        if balance < 0:
            plan.runs_out = first
        for month in plan.months:
            after = balance + month.net
            if plan.runs_out is None and after < 0:
                share = balance / -month.net  # how far into the month the savings last
                day = month.first + timedelta(
                    days=int((share * month.days).to_integral_value(ROUND_FLOOR))
                )
                plan.runs_out = min(day, month.last)
            balance = after
            month.balance = balance
    return plan


def term_plans(user, today, terms=None, include_one_offs=False):
    """Every term of the user (or `terms`) planned, oldest first, sharing one Planner and one
    runway (one-offs left out of its spending average unless `include_one_offs`); each school
    term gets the co-op term that ended last before it."""
    terms = list(Term.objects.for_user(user) if terms is None else terms)
    if not terms:
        return []
    planner = Planner(user)
    projection = None
    if any(status_of(term, today) != Status.PAST for term in terms):
        projection = runway_module.runway(user, today, include_one_offs=include_one_offs)
    plans = [plan_term(term, planner, today, projection) for term in terms]
    plans.sort(key=lambda p: (p.term.start_date, p.term.end_date, p.term.name.casefold()))
    coops = [p for p in plans if p.term.kind == TermKind.COOP]
    for plan in plans:
        if plan.is_school:
            before = [p for p in coops if p.term.end_date < plan.term.start_date]
            plan.previous_coop = before[-1] if before else None
    return plans


def next_school_term(plans):
    """The school term under way, else the next one, else None."""
    for plan in plans:
        if plan.is_school and plan.status != Status.PAST:
            return plan
    return None
