"""Writes to accounts and balances. Every function takes an Actor and audits through core."""

import uuid

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core import services

from .models import (
    INVESTMENT_GROUPS,
    Account,
    BalanceSnapshot,
    HoldingSnapshot,
    HoldingSource,
    InvestmentTransaction,
    Security,
    Source,
)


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
    old_type = Account.objects.filter(pk=account.pk).values_list("type", flat=True).first()
    account = services.update(actor, account, **fields)
    if account.type != old_type:
        # A row's contribution-room flow depends on its account's type (and its transfer
        # half's): imported here, since transactions depends on banking.
        from apps.transactions.services import refresh_registered_flows

        refresh_registered_flows(account.user)
    return account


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


@transaction.atomic
def save_security(actor, user, plaid_security_id, **fields):
    """Creates the user's security for Plaid's ID, or updates it to `fields`."""
    services.check_can_write(actor, user)
    existing = Security.objects.filter(user=user, plaid_security_id=plaid_security_id).first()
    if existing:
        return services.update(actor, existing, **fields)
    return services.create(
        actor, Security, user=user, plaid_security_id=plaid_security_id, **fields
    )


@transaction.atomic
def replace_holdings(actor, account, date, holdings):
    """Makes `holdings` (dicts of security, quantity, price, value and currency) the account's
    snapshot for `date`: rows for the same security are updated, rows for securities no longer
    held are deleted. Rows are Plaid's unless they say `source`."""
    services.check_can_write(actor, account.user)
    existing = {
        row.security_id: row for row in HoldingSnapshot.objects.filter(account=account, date=date)
    }
    saved = []
    for fields in holdings:
        fields = {"source": HoldingSource.PLAID, **fields}
        row = existing.pop(fields["security"].pk, None)
        if row:
            saved.append(services.update(actor, row, **fields))
        else:
            saved.append(
                services.create(
                    actor, HoldingSnapshot, user=account.user, account=account, date=date, **fields
                )
            )
    for row in existing.values():
        services.delete(actor, row)
    return saved


def can_enter_holdings(account):
    """Holdings can be entered by hand for an active investment account, unless its Plaid item
    already provides holdings (Plaid's holdings win)."""
    from apps.plaid_sync.models import HoldingsStatus

    item = account.plaid_item
    return (
        account.group in INVESTMENT_GROUPS
        and not account.archived
        and not (item and item.holdings_status == HoldingsStatus.OK)
    )


@transaction.atomic
def manual_security(actor, user, *, name, ticker, type):
    """The user's security for a hand-entered holding: an existing one with the same ticker
    (any case), or with the same name when there's no ticker, else a new one. A Plaid security
    is reused as Plaid described it; a hand-entered one takes the new name and type."""
    services.check_can_write(actor, user)
    name, ticker = " ".join(name.split()), " ".join(ticker.split()).upper()
    mine = Security.objects.filter(user=user)
    found = (
        mine.filter(ticker__iexact=ticker) if ticker else mine.filter(ticker="", name__iexact=name)
    ).order_by("created_at")
    # Prefer Plaid's description of a security over a hand-entered one.
    existing = next((each for each in found if not each.is_manual), None) or next(iter(found), None)
    if existing is None:
        return services.create(
            actor,
            Security,
            user=user,
            plaid_security_id=f"{Security.MANUAL_PREFIX}{uuid.uuid4().hex}",
            name=name,
            ticker=ticker,
            type=type,
        )
    changes = {"name": name or existing.name, "type": type}
    if existing.is_manual and any(getattr(existing, k) != v for k, v in changes.items()):
        return services.update(actor, existing, **changes)
    return existing


@transaction.atomic
def replace_manual_holdings(actor, account, date, rows):
    """Makes hand-entered `rows` (dicts of name, ticker, type, quantity, price, value and
    currency) the account's snapshot for `date`, replacing whatever that day held. No rows
    removes the day's snapshot."""
    if not can_enter_holdings(account):
        raise ValidationError("This account's holdings come from Plaid.")
    if date > timezone.localdate():
        raise ValidationError("Holdings can't be dated in the future.")
    holdings = {}
    for row in rows:
        security = manual_security(
            actor, account.user, name=row["name"], ticker=row["ticker"], type=row["type"]
        )
        if security.pk in holdings:
            raise ValidationError(f"{security} is listed twice.")
        holdings[security.pk] = {
            "security": security,
            "quantity": row["quantity"],
            "price": row["price"],
            "value": row["value"],
            "currency": row["currency"],
            "source": HoldingSource.MANUAL,
        }
    return replace_holdings(actor, account, date, list(holdings.values()))


@transaction.atomic
def save_investment_transaction(actor, account, plaid_investment_transaction_id, **fields):
    """Creates the account's investment transaction for Plaid's ID, or updates it to `fields`.
    Returns (row, created)."""
    services.check_can_write(actor, account.user)
    existing = InvestmentTransaction.objects.filter(
        account=account, plaid_investment_transaction_id=plaid_investment_transaction_id
    ).first()
    if existing:
        return services.update(actor, existing, **fields), False
    row = services.create(
        actor,
        InvestmentTransaction,
        user=account.user,
        account=account,
        plaid_investment_transaction_id=plaid_investment_transaction_id,
        **fields,
    )
    return row, True


def delete_balance(actor, snapshot):
    services.delete(actor, snapshot)


def _stored_currency(account):
    return Account.objects.filter(pk=account.pk).values_list("currency", flat=True).first()
