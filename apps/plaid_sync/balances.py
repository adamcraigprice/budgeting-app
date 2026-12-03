"""Balances from /accounts/get. These are Plaid's cached balances, refreshed when Plaid last
updated the item from the bank, not the billed real-time /accounts/balance/get, so each is saved
as a BalanceSnapshot (source plaid) under that update's date, not today's: a failing item's old
balance never becomes today's. A balance older than the account's newest snapshot is skipped,
and a hand-entered balance is never replaced by a Plaid one from before it was entered."""

from decimal import Decimal

from django.utils import timezone

from apps.banking import services as banking_services
from apps.banking.models import Account, AccountGroup, BalanceSnapshot, Source

CENT = Decimal("0.01")


def balance_for(account, plaid_account):
    """Plaid's current balance (the amount owed for debt, the total value for investments);
    a cash account without one falls back to its available balance. None when there's
    neither."""
    if plaid_account.current is not None:
        return plaid_account.current
    if account.group == AccountGroup.CASH:
        return plaid_account.available
    return None


def balances_as_of(item):
    """When the item's /accounts/get balances are from: (local date, datetime or None).
    Plaid's last successful update (transactions, else investments); with only failures
    reported, the Link (nothing newer reached Plaid); with no times at all (a new item, or
    /item/get never answered), today, time unknown."""
    updated = item.plaid_updated_at
    if updated is not None:
        return min(timezone.localdate(updated), timezone.localdate()), updated
    if item.transactions_update_failed_at or item.investments_update_failed_at:
        return timezone.localdate(item.created_at), item.created_at
    return timezone.localdate(), None


def _is_newer(snapshot, on, as_of):
    """Whether the account's newest snapshot should stand over Plaid's balance from `on`
    (`as_of`): it's for a later date, or it's a hand-entered one for that date saved after
    Plaid's update (or Plaid's time is unknown)."""
    if snapshot is None or snapshot.date < on:
        return False
    if snapshot.date > on:
        return True
    return snapshot.source == Source.MANUAL and (as_of is None or snapshot.updated_at >= as_of)


def record_balances(actor, item, plaid_accounts):
    """Records each of the item's mapped accounts' balance under `balances_as_of(item)`; a
    balance in another currency than the account's, or one the account already has a newer
    snapshot than, is skipped. Returns how many were recorded."""
    on, as_of = balances_as_of(item)
    mapped = {
        account.plaid_account_id: account
        for account in Account.objects.filter(user=item.user_id, plaid_item=item)
    }
    recorded = 0
    for plaid_account in plaid_accounts:
        account = mapped.get(plaid_account.account_id)
        if account is None or plaid_account.currency != account.currency:
            continue
        balance = balance_for(account, plaid_account)
        if balance is None:
            continue
        newest = BalanceSnapshot.objects.filter(account=account).order_by("-date").first()
        if _is_newer(newest, on, as_of):
            continue
        banking_services.record_balance(
            actor, account, on, balance.quantize(CENT), source=Source.PLAID
        )
        recorded += 1
    return recorded
