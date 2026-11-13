"""The monthly plan: income periods and recurring expenses paid in a month, budgets on top, and
what's projected to be left over, for one month or as a cash flow over the coming months.

Everything is CAD and Decimal, in Python. A month counts each payment dated in it (an every 2
weeks paycheque is paid three times in some months). A budget is the most planned for its
category, so recurring expenses in that category (or a subcategory) count against it: a $900
groceries budget and a $100 recurring grocery box plan $900 in total, not $1,000. Gross income
counts after its estimated tax, CPP and EI (netpay.py).

`Planner(user, changes=...)` plans as if unsaved changes (new or edited income periods,
recurring expenses and budgets) were saved, and `compare` sets that against the plan as it is:
the effect of an AI proposal bundle on projected monthly savings.

Each active sinking fund's monthly contribution (`budgets.funds`) is its own line, from this month
on, and comes off what's left over; savings goals (funds of kind goal) are a "Goals" line of
their own the same way. Earlier months show none: a fund's contribution is worked out from
today. `changes` may hold unsaved or edited goals and funds too (an AI goal proposal)."""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone

from apps.budgets.funds import Book
from apps.budgets.models import Budget, FundKind, SinkingFund
from apps.budgets.periods import Period, Span, convert

from .models import Basis, IncomePeriod, RecurringExpense
from .netpay import NetPay

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


@dataclass
class Line:
    item: object  # an IncomePeriod or RecurringExpense
    payments: int
    total: Decimal
    net: Decimal  # after estimated deductions for gross income, else the total


@dataclass
class BudgetLine:
    budget: Budget
    amount: Decimal  # for the month
    covered: Decimal  # by recurring expenses in its category
    extra: Decimal  # planned on top of them


@dataclass
class FundLine:
    status: object  # a budgets.funds.FundStatus
    amount: Decimal  # to put by this month


@dataclass
class MonthPlan:
    span: Span
    income: list = field(default_factory=list)
    expenses: list = field(default_factory=list)
    budgets: list = field(default_factory=list)
    funds: list = field(default_factory=list)
    goals: list = field(default_factory=list)

    @property
    def net_income(self):
        return sum((line.total for line in self.income if line.item.basis == Basis.NET), ZERO)

    @property
    def gross_income(self):
        return sum((line.total for line in self.income if line.item.basis == Basis.GROSS), ZERO)

    @property
    def gross_income_net(self):
        """Gross income after its estimated deductions."""
        return sum((line.net for line in self.income if line.item.basis == Basis.GROSS), ZERO)

    @property
    def total_income(self):
        return self.net_income + self.gross_income_net

    @property
    def total_recurring(self):
        return sum((line.total for line in self.expenses), ZERO)

    @property
    def total_budgeted_extra(self):
        return sum((line.extra for line in self.budgets), ZERO)

    @property
    def total_spending(self):
        return self.total_recurring + self.total_budgeted_extra

    @property
    def total_funds(self):
        return sum((line.amount for line in self.funds), ZERO)

    @property
    def total_goals(self):
        return sum((line.amount for line in self.goals), ZERO)

    @property
    def left_over(self):
        return self.total_income - self.total_spending - self.total_funds - self.total_goals


@dataclass
class CashFlowMonth:
    plan: MonthPlan
    running_total: Decimal


def kept(change):
    """`[change]`, or nothing for a row marked `removed` (a proposed delete: the plan as if
    it were gone)."""
    return [] if getattr(change, "removed", False) else [change]


class Planner:
    """Loads a user's income periods, recurring expenses and budgets once, then plans any month."""

    def __init__(self, user, changes=(), today=None):
        incomes = list(IncomePeriod.objects.for_user(user).select_related("term"))
        expenses = list(RecurringExpense.objects.for_user(user).select_related("category", "term"))
        budgets = list(Budget.objects.for_user(user).select_related("category", "category__parent"))
        for change in changes:
            for model, rows in (
                (IncomePeriod, incomes),
                (RecurringExpense, expenses),
                (Budget, budgets),
            ):
                if isinstance(change, model):
                    rows[:] = [row for row in rows if row.pk != change.pk] + kept(change)
        self.incomes = sorted(incomes, key=lambda i: (i.start_date, i.label.casefold()))
        self.expenses = sorted(expenses, key=lambda e: (e.label.casefold(), e.start_date))
        budgeted = {budget.category_id for budget in budgets}
        # A subcategory's budget sits inside its parent's, so only the top one counts.
        self.budgets = sorted(
            (b for b in budgets if b.category.parent_id not in budgeted),
            key=lambda b: b.category.name.casefold(),
        )
        self.net_pay = NetPay(user, self.incomes)
        funds = tuple(change for change in changes if isinstance(change, SinkingFund))
        self.funds = Book(user, today or timezone.localdate(), funds)

    def month(self, day):
        span = Span.containing(Period.MONTHLY, day)
        plan = MonthPlan(span)
        for items, lines in ((self.incomes, plan.income), (self.expenses, plan.expenses)):
            for item in items:
                payments = len(item.payment_dates(span.start, span.end))
                if payments:
                    total = item.amount * payments
                    net = total
                    if getattr(item, "basis", None) == Basis.GROSS:
                        net = self.net_pay.net_of(total, span.start.year)
                    lines.append(Line(item, payments, total, net))
        for budget in self.budgets:
            if not budget.is_active_during(span):
                continue
            amount = convert(budget.amount, budget.period, span)
            covered = sum(
                (
                    line.total
                    for line in plan.expenses
                    if line.item.category_id
                    and budget.category_id in (line.item.category_id, line.item.category.parent_id)
                ),
                ZERO,
            )
            plan.budgets.append(BudgetLine(budget, amount, covered, max(amount - covered, ZERO)))
        for status in self.funds.statuses:
            amount = status.month_amount(span)
            if amount:
                lines = plan.goals if status.fund.kind == FundKind.GOAL else plan.funds
                lines.append(FundLine(status, amount))
        return plan

    def cash_flow(self, first_day, months=12):
        """`months` monthly plans from the month holding `first_day`, each with the running
        total of what's left over."""
        result, running, span = [], ZERO, Span.containing(Period.MONTHLY, first_day)
        for _ in range(months):
            plan = self.month(span.start)
            running += plan.left_over
            result.append(CashFlowMonth(plan, running))
            span = span.next()
        return result


@dataclass
class MonthChange:
    span: Span
    before: Decimal  # left over as planned now
    after: Decimal  # left over with the changes

    @property
    def change(self):
        return self.after - self.before


@dataclass
class Comparison:
    """Projected left over (savings) per month, now and with some unsaved changes."""

    months: list  # MonthChange for every month in the window

    @property
    def changed(self):
        return [month for month in self.months if month.change]

    @property
    def total_before(self):
        return sum((month.before for month in self.months), ZERO)

    @property
    def total_after(self):
        return sum((month.after for month in self.months), ZERO)

    @property
    def total_change(self):
        return self.total_after - self.total_before

    def _average(self, total):
        return (total / len(self.months)).quantize(CENT, rounding=ROUND_HALF_UP)

    @property
    def average_before(self):
        return self._average(self.total_before)

    @property
    def average_after(self):
        return self._average(self.total_after)

    @property
    def average_change(self):
        return self.average_after - self.average_before


def _first_day(change):
    return getattr(change, "start_date", None)


def compare(user, changes, today, months=12, start=None):
    """The plan now and with `changes` (unsaved IncomePeriod, RecurringExpense, Budget and
    SinkingFund objects; an edited one keeps its pk, a stored one marked `removed` is left
    out) over `months` months: from this month, or
    from the month the earliest change starts when that's past the window. `start` (a day)
    fixes the first month instead (a scenario's window)."""
    first = Span.containing(Period.MONTHLY, start or today)
    starts = [day for day in map(_first_day, changes) if day is not None]
    last = first
    for _ in range(months - 1):
        last = last.next()
    if start is None and starts and min(starts) > last.end:
        first = Span.containing(Period.MONTHLY, min(starts))
    before = Planner(user, today=today).cash_flow(first.start, months)
    after = Planner(user, changes, today=today).cash_flow(first.start, months)
    return Comparison(
        [
            MonthChange(old.plan.span, old.plan.left_over, new.plan.left_over)
            for old, new in zip(before, after, strict=True)
        ]
    )
