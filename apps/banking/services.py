"""Writes to accounts and balances. Every function takes an Actor and audits through core."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core import services

from .models import Account, BalanceSnapshot, Source


@transaction.atomic
def create_account(actor, *, opening_balance=None, balance_date=None, **fields):
    """Creates an account, plus its first balance when `opening_balance` is given."""
    account = services.create(actor, Account, **fields)
    if opening_balance is not None:
        record_balance(actor, account, balance_date or timezone.localdate(), opening_balance)
    return account


def update_account(actor, account, **fields):
    if "currency" in fields and fields["currency"] != _stored_currency(account):
        if account.is_plaid:
            raise ValidationError({"currency": "Plaid sets this account's currency."})
        if account.balances.exists():
            raise ValidationError(
                {"currency": "This account has balances in its currency, so it can't change."}
            )
    return services.update(actor, account, **fields)


def set_archived(actor, account, archived):
    return services.update(actor, account, archived=archived)


@transaction.atomic
def record_balance(actor, account, date, balance, source=Source.MANUAL):
    """Saves the balance for that date, replacing an earlier entry for the same date."""
    services.check_can_write(actor, account.user)
    existing = BalanceSnapshot.objects.filter(account=account, date=date).first()
    if existing:
        return services.update(actor, existing, balance=balance, source=source)
    return services.create(
        actor,
        BalanceSnapshot,
        user=account.user,
        account=account,
        date=date,
        balance=balance,
        currency=account.currency,
        source=source,
    )


def delete_balance(actor, snapshot):
    services.delete(actor, snapshot)


def _stored_currency(account):
    return Account.objects.filter(pk=account.pk).values_list("currency", flat=True).first()
