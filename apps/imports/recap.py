"""What an import changed, shown once it's in: money in and out, where it went, budgets now over
or nearly, and each account's new balance. Python adds it all up from the saved transactions;
the page's Ask button hands the question, not these figures, to the assistant."""

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cached_property

from django.utils import timezone

from apps.banking.models import INVESTMENT_GROUPS, BalanceSnapshot
from apps.budgets import summary
from apps.core import fx
from apps.core.money import Currency
from apps.insights import charts
from apps.transactions import transfers
from apps.transactions.models import Transaction, TransactionKind

from .models import BatchKind, BatchStatus

TOP_CATEGORIES = 5
NEARLY = Decimal("0.9")  # of a budget


@dataclass
class Recap:
    batches: list
    count: int = 0
    spent: Decimal = Decimal(0)  # CAD; refunds count against it
    received: Decimal = Decimal(0)
    unsorted_in: Decimal = Decimal(0)  # the part of `received` with no category yet
    transfers: int = 0
    possible_transfers: int = 0  # pairs with a row in this import, still to be marked
    uncategorized: int = 0
    unconverted: int = 0
    categories: list = field(default_factory=list)  # (name, amount, percent of the biggest)
    over: list = field(default_factory=list)  # this month's budget rows
    nearly: list = field(default_factory=list)

    @cached_property
    def balances(self):
        """(batch, the date of a newer balance or None) for each closing balance it added or
        replaced, unless that's been changed since: only an account's newest balance is the one
        in today's net worth."""
        saved = [batch for batch in self.batches if batch.closing_date]
        known = defaultdict(dict)
        for account, day, balance in BalanceSnapshot.objects.filter(
            account__in=[batch.account_id for batch in saved]
        ).values_list("account", "date", "balance"):
            known[account][day] = balance
        return [
            (batch, newest if (newest := max(there)) > batch.closing_date else None)
            for batch in saved
            if (there := known[batch.account_id]).get(batch.closing_date) == batch.closing_balance
        ]

    @property
    def no_balance(self):
        """The accounts that still have no balance at all, so net worth leaves them out."""
        accounts = {batch.account_id: batch.account for batch in self.batches}
        known = set(
            BalanceSnapshot.objects.filter(account__in=accounts).values_list("account", flat=True)
        )
        return [
            account
            for pk, account in accounts.items()
            if pk not in known and account.group not in INVESTMENT_GROUPS
        ]


def for_group(group, today=None):
    """The group's Recap, or None when it brought in no transactions and no balance."""
    batches = list(
        group.batches.filter(status=BatchStatus.COMMITTED, kind=BatchKind.TRANSACTIONS)
        .select_related("account")
        .order_by("created_at")
    )
    rows = list(
        Transaction.objects.for_user(group.user)
        .filter(import_batch__in=batches)
        .select_related("category", "category__parent")
    )
    recap = Recap(batches=batches, count=len(rows))
    if not rows:
        return recap if recap.balances else None
    rates = fx.rates_for(row.date for row in rows if row.currency != Currency.CAD)
    totals, touched = defaultdict(Decimal), set()
    for row in rows:
        if row.kind == TransactionKind.TRANSFER:
            recap.transfers += 1
            continue
        if row.category_id is None:
            recap.uncategorized += 1
        cad = rates.to_cad(row.amount, row.currency, row.date)
        if cad is None:
            recap.unconverted += 1
        elif row.kind == TransactionKind.INCOME:
            recap.received += cad
            if row.category_id is None:
                recap.unsorted_in += cad
        else:
            recap.spent -= cad
            top = row.category and (row.category.parent or row.category)
            totals[top.name if top else "Uncategorized"] -= cad
            touched |= {row.category_id, top.pk} if top else set()
    imported = {row.pk for row in rows}
    recap.possible_transfers = sum(
        not imported.isdisjoint(pair.ids) for pair in transfers.possible(group.user)
    )
    ranked = sorted(((amount, name) for name, amount in totals.items() if amount > 0), reverse=True)
    recap.categories = [
        (name, amount, int(amount / ranked[0][0] * 100)) for amount, name in ranked[:TOP_CATEGORIES]
    ]
    today = today or timezone.localdate()
    month = charts.month_containing(today)
    if any(month.start <= row.date <= month.end for row in rows):
        for each in summary.overview(group.user, month).rows:
            if each.budget.category_id not in touched:
                continue
            if each.over:
                recap.over.append(each)
            elif each.available and each.spent >= each.available * NEARLY:
                recap.nearly.append(each)
    return recap
