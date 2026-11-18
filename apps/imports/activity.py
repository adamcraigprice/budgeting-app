"""Brokerage activity imports (Milestone 12, docs/features/brokerage-activity-import.md):
rows of a Wealthsimple, Qtrade or Disnat activity export, staged as PendingInvestmentRows for
review and confirmed into the investment ledger (`InvestmentTransaction`), never into budget
transactions.

Each row is saved under a fingerprint of what identifies it in the file (wealth-sleuth's dedup
hash: brokerage, date, settlement date, symbol, quantity, price, amount and type), so the same
row imported again from an overlapping file is a duplicate.
"""

import hashlib
from dataclasses import dataclass
from datetime import date as Date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction

from apps.banking.models import (
    INVESTMENT_GROUPS,
    AccountGroup,
    InvestmentTransaction,
    InvestmentType,
)
from apps.core import services

from . import cleaning
from .models import BatchKind, ImportBatch, ImportGroup, PendingInvestmentRow

# Subtypes of a cash row that put money into or take it out of a registered account.
CONTRIBUTION_SUBTYPES = frozenset({"contribution", "deposit"})
QUANTITY_PLACES = Decimal("0.000001")
# The same cap as statement files (decision "Import pipeline details").
MAX_ROWS = 3000


@dataclass
class ActivityRow:
    """One row of an activity file, normalised by its parser. `amount` is the cash effect on
    the account (negative is cash out: a buy); `quantity` is signed for transfers."""

    date: Date
    type: str  # InvestmentType
    amount: Decimal
    currency: str
    subtype: str = ""
    settlement_date: Date | None = None
    symbol: str = ""
    name: str = ""
    quantity: Decimal = Decimal(0)
    price: Decimal | None = None
    fees: Decimal = Decimal(0)
    description: str = ""


def fingerprint(brokerage, row):
    """`import:<sha256>` of the fields that identify the row in its brokerage's files."""
    parts = [
        brokerage,
        row.date.isoformat(),
        row.settlement_date.isoformat() if row.settlement_date else "",
        row.symbol.strip().upper(),
        str(row.quantity.quantize(QUANTITY_PLACES).normalize()),
        str(row.price.normalize()) if row.price is not None else "",
        str(row.amount.normalize()),
        row.type,
        row.subtype,
    ]
    digest = hashlib.sha256("|".join(parts).encode()).hexdigest()
    return f"{InvestmentTransaction.IMPORT_PREFIX}{digest}"


def is_contribution(account, row):
    """Cash put into a registered account (the same rule as Plaid's rows)."""
    return (
        account.group == AccountGroup.REGISTERED
        and row.type == InvestmentType.CASH
        and row.subtype in CONTRIBUTION_SUBTYPES
        and row.amount > 0
    )


def _text(value, length):
    return cleaning.collapse(cleaning.strip_identifiers(value or ""))[:length].strip()


@db_transaction.atomic
def stage(actor, account, brokerage, parser, rows, file_sha256, group=None, skipped=0):
    """Creates an activity batch for `account` with `rows` (ActivityRows) waiting for review,
    in `group` or a new group of its own. A row whose fingerprint is already in the account's
    ledger, or earlier in this file, starts as a duplicate. Returns the batch."""
    services.check_can_write(actor, account.user)
    if account.group not in INVESTMENT_GROUPS:
        raise ValidationError("Brokerage activity goes into an investment account.")
    if not rows:
        raise ValidationError("No activity rows were found in this file.")
    if len(rows) > MAX_ROWS:
        raise ValidationError(f"Activity files can have at most {MAX_ROWS:,} rows.")
    if group is None:
        group = services.create(actor, ImportGroup, user=account.user)
    elif group.user_id != account.user_id:
        raise ValidationError("Add files to your own imports only.")
    dates = [row.date for row in rows]
    batch = services.create(
        actor,
        ImportBatch,
        user=account.user,
        group=group,
        account=account,
        parser=parser,
        kind=BatchKind.INVESTMENT_ACTIVITY,
        file_sha256=file_sha256,
        row_count=len(rows),
        skipped_count=skipped,
        first_date=min(dates),
        last_date=max(dates),
    )
    keys = [fingerprint(brokerage, row) for row in rows]
    saved = set(
        InvestmentTransaction.objects.filter(
            account=account, plaid_investment_transaction_id__in=keys
        ).values_list("plaid_investment_transaction_id", flat=True)
    )
    seen = set()
    pending = []
    for position, (row, key) in enumerate(zip(rows, keys, strict=True)):
        pending.append(
            PendingInvestmentRow(
                user=account.user,
                batch=batch,
                position=position,
                date=row.date,
                settlement_date=row.settlement_date,
                type=row.type,
                subtype=row.subtype[:40],
                symbol=_text(row.symbol, 30),
                name=_text(row.name, 200),
                quantity=row.quantity,
                price=row.price,
                amount=row.amount,
                fees=row.fees,
                currency=row.currency,
                description=_text(row.description, 500),
                fingerprint=key,
                is_duplicate=key in saved or key in seen,
                is_contribution=is_contribution(account, row),
            )
        )
        seen.add(key)
    # Pending rows are short-lived and purged, so they aren't audited one by one; the batch is.
    PendingInvestmentRow.objects.bulk_create(pending)
    return batch


def delete_imported(actor, batch):
    """Deletes the investment transactions an activity batch created (its undo)."""
    for row in batch.investment_transactions.all():
        services.delete(actor, row)
