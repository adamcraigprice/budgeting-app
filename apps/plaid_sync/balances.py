"""Balances from /accounts/get: each mapped account gets the day's BalanceSnapshot (source
plaid). These are Plaid's cached balances, refreshed when Plaid last updated the item, not the
billed real-time /accounts/balance/get."""

from decimal import Decimal

from django.utils import timezone

from apps.banking import services as banking_services
from apps.banking.models import Account, AccountGroup, Source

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


def record_balances(actor, item, plaid_accounts, on=None):
    """Records today's balance (or `on`'s) for each of the item's mapped accounts; a balance
    in another currency than the account's is skipped. Returns how many were recorded."""
    on = on or timezone.localdate()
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
        banking_services.record_balance(
            actor, account, on, balance.quantize(CENT), source=Source.PLAID
        )
        recorded += 1
    return recorded
