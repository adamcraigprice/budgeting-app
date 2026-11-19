"""Merging a manual account into a Plaid account: statements imported before the bank was linked
join the Plaid account's history, and rows Plaid also synced become one row each."""

from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db import transaction

from apps.core import services
from apps.imports.models import BatchStatus, ImportBatch
from apps.transactions import dedupe
from apps.transactions import services as transaction_services
from apps.transactions.models import Transaction, TransactionSource

from .models import Account, BalanceSnapshot, InvestmentTransaction


@dataclass
class MergeResult:
    moved: int = 0
    merged: int = 0
    balances: int = 0


def merge_targets(account):
    """The Plaid accounts `account` can merge into: the owner's, same currency, not archived."""
    if account.is_plaid:
        return Account.objects.none()
    return Account.objects.for_user(account.user).filter(
        source="plaid", currency=account.currency, archived=False
    )


@transaction.atomic
def merge_into_plaid(actor, source, target):
    """Moves the manual account's transactions, imported files and balances into the Plaid
    account, merges imported rows Plaid also synced (dedupe.matches, then
    merge_duplicate), and archives the manual account. A balance on a date the Plaid account
    already has is dropped. Refused while the account has files waiting for review or an
    investment ledger (imported brokerage activity)."""
    services.check_can_write(actor, source.user)
    services.check_can_write(actor, target.user)
    if not merge_targets(source).filter(pk=target.pk).exists():
        raise ValidationError("Pick one of your Plaid accounts in the same currency.")
    if ImportBatch.objects.filter(account=source, status=BatchStatus.PARSED).exists():
        raise ValidationError(
            "This account has statements waiting for review. Import or discard them first."
        )
    if InvestmentTransaction.objects.filter(account=source).exists():
        # The ledger can't follow its files: the Plaid account's own activity would count every
        # deposit twice in returns and contribution room (decisions.md, "Activity import guards
        # from the v1.1 release review").
        raise ValidationError(
            "This account has imported brokerage activity. Undo those activity files first "
            "(Imports), then merge: the Plaid account brings its own activity."
        )
    result = MergeResult()
    moved = transaction_services.move_transactions(actor, source, target)
    result.moved = len(moved)
    for batch in ImportBatch.objects.filter(account=source):
        services.update(actor, batch, account=target)
    taken = set(BalanceSnapshot.objects.filter(account=target).values_list("date", flat=True))
    for snapshot in BalanceSnapshot.objects.filter(account=source):
        if snapshot.date in taken:
            services.delete(actor, snapshot)
        else:
            services.update(actor, snapshot, account=target)
            result.balances += 1
    imported = [
        row
        for row in moved
        if row.source == TransactionSource.IMPORT and not row.plaid_transaction_id
    ]
    synced = list(
        Transaction.objects.filter(account=target, source=TransactionSource.PLAID).order_by(
            "date", "created_at"
        )
    )
    for synced_row, imported_row in dedupe.matches(synced, imported):
        transaction_services.merge_duplicate(actor, synced_row, imported_row)
        result.merged += 1
    services.update(actor, source, archived=True)
    return result
