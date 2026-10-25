"""The monthly plan: income periods and recurring expenses paid in a month, budgets on top, and
what's projected to be left over, for one month or as a cash flow over the coming months.

Everything is CAD and Decimal, in Python. A month counts each payment dated in it (an every 2
weeks paycheque is paid three times in some months). A budget is the most planned for its
category, so recurring expenses in that category (or a subcategory) count against it: a $900
groceries budget and a $100 recurring grocery box plan $900 in total, not $1,000. Gross income
counts after its estimated tax, CPP and EI (netpay.py)."""

from dataclasses import dataclass, field
from decimal import Decimal

from apps.budgets.models import Budget
from apps.budgets.periods import Period, Span, convert

from .models import Basis, IncomePeriod, RecurringExpense
from .netpay import NetPay

ZERO = Decimal("0.00")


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
class MonthPlan:
    span: Span
    income: list = field(default_factory=list)
    expenses: list = field(default_factory=list)
    budgets: list = field(default_factory=list)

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
    def left_over(self):
        return self.total_income - self.total_spending


@dataclass
class CashFlowMonth:
    plan: MonthPlan
    running_total: Decimal


class Planner:
    """Loads a user's income periods, recurring expenses and budgets once, then plans any month."""

    def __init__(self, user):
        self.incomes = sorted(
            IncomePeriod.objects.for_user(user), key=lambda i: (i.start_date, i.label.casefold())
        )
        self.expenses = sorted(
            RecurringExpense.objects.for_user(user).select_related("category"),
            key=lambda e: (e.label.casefold(), e.start_date),
        )
        budgets = list(Budget.objects.for_user(user).select_related("category", "category__parent"))
        budgeted = {budget.category_id for budget in budgets}
        # A subcategory's budget sits inside its parent's, so only the top one counts.
        self.budgets = sorted(
            (b for b in budgets if b.category.parent_id not in budgeted),
            key=lambda b: b.category.name.casefold(),
        )
        self.net_pay = NetPay(user, self.incomes)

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
