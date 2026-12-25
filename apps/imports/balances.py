"""The balance a statement leaves its account with. Without this an import only ever changed
spending: net worth stayed where Plaid (or the user) last left it.

Two sources, both confirmed by the user on the review: the closing balance the file states, or,
when it has none, one counted forward from the account's last known balance and everything that
has moved since. Confirmed balances are saved as the user's own (Source.MANUAL), so an older
Plaid balance never replaces them, and undoing the import takes them back."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from apps.banking import services as banking
from apps.banking.models import INVESTMENT_GROUPS, BalanceSnapshot
from apps.core import services
from apps.transactions.models import Transaction

from .models import BatchKind


@dataclass
class Offer:
    """A balance the review offers to save for one batch's account."""

    date: date
    amount: Decimal | None  # None when there's nothing to count from: the user can type it
    counted: bool  # worked out here, not stated by the file
    ticked: bool
    note: str
    previous: Decimal | None = None  # the account's latest balance before this one


def counted(account, day, extra=Decimal(0)):
    """(balance, the date it was counted from) on `day`: the last balance before it, plus every
    transaction since and `extra`. None when the account has no earlier balance."""
    base = account.balances.filter(date__lt=day).order_by("-date").first()
    if base is None:
        return None
    since = Transaction.objects.filter(
        user=account.user_id, account=account, date__gt=base.date, date__lte=day
    )
    moved = sum(since.values_list("amount", flat=True), extra)
    return (base.balance - moved if account.is_debt else base.balance + moved), base.date


def offers(batches, rows):
    """{batch.pk: Offer} for the review's `batches`; `rows` are their pending rows, of which the
    ones starting ticked count towards a counted balance. A file that's already in another account
    (`batch.elsewhere`, set by the view) starts with its balance unticked, like its rows: saved in
    both, the same money would count twice."""
    batches = [
        batch
        for batch in batches
        if batch.kind == BatchKind.TRANSACTIONS
        and batch.last_date
        and batch.account.group not in INVESTMENT_GROUPS
    ]
    latest = {}
    for batch in sorted(batches, key=lambda each: (not each.elsewhere, each.last_date)):
        latest[batch.account_id] = batch
    found = {}
    for batch in batches:
        saved = {snapshot.date: snapshot for snapshot in batch.account.balances.all()}
        if batch.closing_balance is not None:
            offer = _stated(batch, saved)
        elif batch == latest[batch.account_id]:
            offer = _counted(batch, saved, rows)
        else:
            continue  # a later file in this review carries the account further
        if offer is not None:
            found[batch.pk] = offer
    return found


def _before(saved, day):
    return max(
        (each for each in saved.values() if each.date < day), key=lambda s: s.date, default=None
    )


def _stated(batch, saved):
    there = saved.get(batch.closing_date)
    if there is not None and there.balance == batch.closing_balance:
        return None  # nothing to change
    previous = _before(saved, batch.closing_date)
    if there is None:
        note = "From the file."
    else:
        note = "From the file. This day already has another balance, so tick it to replace that."
    newest = max(saved, default=batch.closing_date)
    if newest > batch.closing_date:
        note += (
            f" You have a newer balance from {newest:%b} {newest.day}, which still counts today."
        )
    return Offer(
        date=batch.closing_date,
        amount=batch.closing_balance,
        counted=False,
        ticked=there is None and not batch.elsewhere,
        note=note,
        previous=there.balance if there else previous.balance if previous else None,
    )


def _counted(batch, saved, rows):
    day = batch.last_date
    if any(each >= day for each in saved):
        return None  # the account already knows a later balance
    previous = _before(saved, day)
    if previous is None:
        return Offer(day, None, True, False, "This file doesn't say. Add it if you know it.")
    extra = sum(
        (
            row.amount
            for row in rows
            if row.batch.account_id == batch.account_id
            and not row.is_duplicate
            and not row.batch.elsewhere
            and previous.date < row.date <= day
        ),
        Decimal(0),
    )
    balance, since = counted(batch.account, day, extra)
    return Offer(
        date=day,
        amount=balance,
        counted=True,
        ticked=not batch.elsewhere,
        note=f"Counted from your balance on {since:%b} {since.day} and what moved since.",
        previous=previous.balance,
    )


def save(actor, batch, amount=None):
    """Records the balance for a confirmed batch: `amount` as the user left it, or None to count
    it from what's now in the account. The batch remembers a balance it added, for undo."""
    day = batch.closing_date or batch.last_date
    if amount is None:
        if (found := counted(batch.account, day)) is None:
            return batch
        amount = found[0]
    existed = BalanceSnapshot.objects.filter(account=batch.account, date=day).exists()
    snapshot = banking.record_balance(actor, batch.account, day, amount)
    return services.update(
        actor,
        batch,
        closing_balance=amount,
        closing_date=day,
        balance_snapshot=None if existed else snapshot,
    )


def leave(actor, batch):
    """Forgets the balance the file states when it wasn't saved, so that a confirmed batch with a
    closing balance is one that added or replaced it (the result message and recap.py)."""
    if batch.closing_date is None:
        return batch
    return services.update(actor, batch, closing_balance=None, closing_date=None)


def added(batch):
    """The balance this import added, unless it's been changed since; else None."""
    snapshot = batch.balance_snapshot
    return snapshot if snapshot and snapshot.balance == batch.closing_balance else None


def take_back(actor, batch):
    """Undo's half: deletes the balance this import added, unless it's been changed since."""
    if snapshot := added(batch):
        banking.delete_balance(actor, snapshot)
        batch.refresh_from_db()
    return batch
