"""Spending against budgets for one day, week or month. Budgets are CAD: a USD row counts at the
Bank of Canada rate on its date (`core.fx`), and one with no rate yet is left out and counted so
the page can say so.

Spending is net: expense-category rows in the period, money out minus refunds. A budget on a
parent category also counts its subcategories. In its own period a budget can spend its amount
and what earlier periods carried in (`rollover`), as safe to spend counts it; seen as another
period length it is only the converted amount. All sums are Decimal, in Python."""

from dataclasses import dataclass, field
from decimal import Decimal
from urllib.parse import urlencode

from django.urls import reverse

from apps.core import fx
from apps.core.money import Currency
from apps.transactions.models import Transaction, TransactionKind

from . import rollover
from .models import Budget
from .periods import CENT, convert

ZERO = Decimal("0.00")


@dataclass
class BudgetRow:
    budget: Budget
    amount: Decimal  # per the viewed period
    approximate: bool  # converted from another period length
    spent: Decimal
    transactions_url: str
    carried_in: Decimal = ZERO  # leftover from earlier periods, or their overspend (negative)

    @property
    def available(self):
        """What the period can spend: the amount and the carry, never below $0."""
        return max(self.amount + self.carried_in, ZERO)

    @property
    def overspend_carried(self):
        return max(-self.carried_in, ZERO)

    @property
    def carry_note(self):
        """ "incl. $41.15 carried in", for the text a page or card writes itself, or ""."""
        if self.carried_in > 0:
            return f"incl. ${self.carried_in:,.2f} carried in"
        if self.carried_in < 0:
            return f"after ${self.overspend_carried:,.2f} overspend carried in"
        return ""

    @property
    def remaining(self):
        return self.available - self.spent

    @property
    def over(self):
        return self.spent > self.available

    @property
    def over_by(self):
        return self.spent - self.available

    @property
    def used_up_before(self):
        """An earlier overspend took all of this period, which then spent nothing: that's not a
        budget kept, and not one it went over either. A net refund counts as nothing spent, as in
        `rollover`, unless it's more than what the overspend still takes."""
        missing = -(self.amount + self.carried_in)
        return self.overspend_carried > 0 and self.spent <= 0 and missing >= -self.spent

    @property
    def why(self):
        """The question an over budget offers the assistant (a category's name, nothing else)."""
        return f"Why is {self.budget.category.name} over budget this month?"

    # <meter> bounds: amber from 80%, red once the budget is used up. A period whose carried
    # overspend leaves nothing to spend still needs a bar with some length.
    @property
    def meter_max(self):
        return max(self.available, CENT)

    @property
    def meter_value(self):
        return min(max(self.spent, ZERO), self.meter_max)

    @property
    def meter_low(self):
        return (self.meter_max * Decimal("0.8")).quantize(CENT)

    @property
    def meter_high(self):
        return self.meter_max - CENT


@dataclass
class Overview:
    span: object
    rows: list = field(default_factory=list)
    total_budgeted: Decimal = ZERO
    total_available: Decimal = ZERO  # that with what earlier periods carried in
    total_spent: Decimal = ZERO
    unbudgeted_spent: Decimal = ZERO
    unconverted: int = 0  # USD rows left out for want of a rate

    @property
    def total_carried_in(self):
        return self.total_available - self.total_budgeted

    @property
    def total_overspend_carried(self):
        return max(-self.total_carried_in, ZERO)

    @property
    def total_out(self):
        """Everything spent in the span, in a budget or not."""
        return self.total_spent + self.unbudgeted_spent

    @property
    def total_remaining(self):
        return self.total_available - self.total_spent

    @property
    def total_over(self):
        return self.total_spent - self.total_available


def overview(user, span):
    """Every budget active during `span`, with its amount converted to the span's period."""
    budgets = [
        budget
        for budget in Budget.objects.for_user(user).select_related("category", "category__parent")
        if budget.is_active_during(span)
    ]
    budgets.sort(key=lambda b: _tree_key(b.category))
    budgeted_ids = {budget.category_id for budget in budgets}

    expenses = Transaction.objects.for_user(user).filter(
        kind=TransactionKind.EXPENSE, date__gte=span.start, date__lte=span.end
    )
    by_category = {}  # category id -> net spending (positive is money out)
    result = Overview(span)
    rows = list(
        expenses.values_list("category_id", "category__parent_id", "amount", "currency", "date")
    )
    rates = fx.rates_for(day for *_, currency, day in rows if currency != Currency.CAD)
    for category_id, parent_id, amount, currency, day in rows:
        cad = rates.to_cad(amount, currency, day)
        if cad is None:
            result.unconverted += 1
            continue
        spent = -cad
        for key in {category_id, parent_id} - {None}:
            by_category[key] = by_category.get(key, ZERO) + spent
        if category_id in budgeted_ids or parent_id in budgeted_ids:
            result.total_spent += spent
        else:
            result.unbudgeted_spent += spent

    for budget in budgets:
        amount = convert(budget.amount, budget.period, span)
        own_period = budget.period == span.period
        settled = rollover.settlements(budget) if own_period else []
        row = BudgetRow(
            budget=budget,
            amount=amount,
            approximate=not own_period,
            spent=by_category.get(budget.category_id, ZERO),
            transactions_url=_transactions_url(budget.category, span),
            carried_in=rollover.carried_into(budget, settled, span),
        )
        result.rows.append(row)
        # A subcategory's budget sits inside its parent's, so only the parent's counts.
        if budget.category.parent_id not in budgeted_ids:
            result.total_budgeted += amount
            result.total_available += row.available
    return result


def _tree_key(category):
    parent = category.parent
    top = parent.name if parent else category.name
    return (top.casefold(), parent is not None, category.name.casefold())


def _transactions_url(category, span):
    query = urlencode(
        {
            "category": category.pk,
            "kind": TransactionKind.EXPENSE,
            "start": span.start.isoformat(),
            "end": span.end.isoformat(),
        }
    )
    return f"{reverse('transaction_list')}?{query}"
