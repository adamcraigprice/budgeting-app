"""Brokerage activity imports (Milestone 12, docs/features/brokerage-activity-import.md):
rows of a Wealthsimple, Qtrade or Disnat activity export, staged as PendingInvestmentRows for
review and confirmed into the investment ledger (`InvestmentTransaction`), never into budget
transactions.

Each row is saved under a fingerprint of what identifies it in the file (wealth-sleuth's dedup
hash: brokerage, date, settlement date, symbol, quantity, price, amount and type), so the same
row imported again from an overlapping file is a duplicate. Identical rows within one file
(two equal fills of an order) are told apart by their occurrence, so both are kept.
"""

import hashlib
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.utils import timezone

from apps.banking import derive
from apps.banking import services as banking_services
from apps.banking.models import (
    INVESTMENT_GROUPS,
    AccountGroup,
    InvestmentTransaction,
    InvestmentType,
    Security,
)
from apps.core import audit, services
from apps.core.money import Currency

from . import cleaning
from .models import BatchKind, BatchStatus, ImportBatch, ImportGroup, PendingInvestmentRow
from .parsers.activity import (  # noqa: F401 (ActivityRow is this module's row type)
    ActivityRow,
    normalise_symbol,
    security_type,
)

# Subtypes of a cash row that put money into or take it out of a registered account.
CONTRIBUTION_SUBTYPES = frozenset({"contribution", "deposit"})
WITHDRAWAL_SUBTYPES = frozenset({"withdrawal"})
QUANTITY_PLACES = Decimal("0.000001")
# The same cap as statement files (decision "Import pipeline details").
MAX_ROWS = 3000


def fingerprint(brokerage, row, occurrence=0):
    """`import:<sha256>` of the fields that identify the row in its brokerage's files, and
    `occurrence`: 0 for the first row like it in the file, 1 for the next, and so on. The first
    one's hash is unchanged from before occurrences were counted, so rows already saved still
    match."""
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
    if occurrence:
        parts.append(f"#{occurrence}")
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


def is_withdrawal(account, row):
    """Cash taken out of a registered account (counted as contributions.movements does)."""
    return (
        account.group == AccountGroup.REGISTERED
        and row.type == InvestmentType.CASH
        and row.subtype in WITHDRAWAL_SUBTYPES
        and row.amount < 0
    )


def _text(value, length):
    return cleaning.collapse(cleaning.strip_identifiers(value or ""))[:length].strip()


@db_transaction.atomic
def stage(
    actor,
    account,
    brokerage,
    parser,
    rows,
    file_sha256,
    group=None,
    skipped=0,
    opened_account=False,
):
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
    if not banking_services.can_enter_holdings(account) or (
        InvestmentTransaction.objects.filter(account=account)
        .exclude(plaid_investment_transaction_id__startswith=InvestmentTransaction.IMPORT_PREFIX)
        .exists()
    ):
        # Plaid's activity and the file's would both count in returns and contribution room.
        raise ValidationError(
            "This account's investment activity comes from Plaid, so an activity file would "
            "count it twice. Import it into a manual investment account instead."
        )
    for number, row in enumerate(rows, start=1):
        if row.currency not in Currency.values:
            raise ValidationError(
                f"Activity row {number} is in {row.currency[:3]!r}; only "
                f"{' and '.join(Currency.values)} rows can be imported."
            )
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
        opened_account=opened_account,
    )
    counts = {}
    keys = []
    for row in rows:
        first = fingerprint(brokerage, row)
        keys.append(fingerprint(brokerage, row, counts.get(first, 0)))
        counts[first] = counts.get(first, 0) + 1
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
    """Deletes the investment transactions an activity batch created (its undo) and rebuilds
    the account's derived holdings."""
    if batch.kind != BatchKind.INVESTMENT_ACTIVITY:
        return
    for row in batch.investment_transactions.all():
        services.delete(actor, row)
    derive.rebuild(actor, batch.account)


class SecurityBook:
    """The user's securities by normalised symbol (`.TO`, `-U` and `-C` dropped), so an
    imported `XEQT.TO` finds the XEQT a Plaid sync or a hand-entered holding already made. A
    symbol nobody has yet becomes a new security through `manual_security`, named and typed
    from the file (an ETF when the name says ETF or TRUST, else equity)."""

    def __init__(self, actor, user):
        self.actor = actor
        self.user = user
        self.found = {}
        for security in (
            Security.objects.filter(user=user).exclude(ticker="").order_by("created_at")
        ):
            key = normalise_symbol(security.ticker)
            # Prefer Plaid's description of a security over a hand-entered one.
            if key not in self.found or (self.found[key].is_manual and not security.is_manual):
                self.found[key] = security

    def security(self, symbol, name):
        key = normalise_symbol(symbol)
        if not key:
            return None
        if key not in self.found:
            self.found[key] = banking_services.manual_security(
                self.actor, self.user, name=name, ticker=key, type=security_type(name)
            )
        return self.found[key]


@db_transaction.atomic
def confirm(actor, batch, excluded=()):
    """Saves an activity batch's pending rows as investment transactions on its account, except
    the `excluded` row IDs and rows whose fingerprint is already in the account's ledger (a
    duplicate, or saved since the file was read). The rows (and their raw text) are deleted
    afterwards, and the account's derived holdings are rebuilt. `batch` must be locked and
    waiting for review (services.confirm_batch)."""
    services.check_can_write(actor, batch.user)
    if batch.kind != BatchKind.INVESTMENT_ACTIVITY:
        raise ValidationError("Only a brokerage activity file is confirmed into the ledger.")
    if batch.account.group not in INVESTMENT_GROUPS:
        raise ValidationError("Brokerage activity goes into an investment account.")
    excluded = set(excluded)
    rows = list(batch.investment_rows.all())
    saved = set(
        InvestmentTransaction.objects.filter(
            account=batch.account,
            plaid_investment_transaction_id__in=[row.fingerprint for row in rows],
        ).values_list("plaid_investment_transaction_id", flat=True)
    )
    book = SecurityBook(actor, batch.user)
    new = []
    for row in rows:
        if row.pk in excluded or row.is_duplicate or row.fingerprint in saved:
            continue
        obj = InvestmentTransaction(
            user=batch.user,
            account=batch.account,
            plaid_investment_transaction_id=row.fingerprint,
            import_batch=batch,
            date=row.date,
            security=book.security(row.symbol, row.name),
            type=row.type,
            subtype=row.subtype,
            quantity=row.quantity,
            price=row.price,
            amount=row.amount,
            fees=row.fees,
            currency=row.currency,
            description=row.description,
            is_contribution=row.is_contribution,
        )
        # The owner, account, batch and securities are already the user's (checked above and
        # by SecurityBook), and the fingerprints are unique here, so the per-row foreign key and
        # uniqueness queries are skipped: up to 3,000 rows save in a few queries, well inside
        # a request (the unique constraint still guards the database).
        obj.full_clean(
            exclude=["user", "account", "import_batch", "security"],
            validate_unique=False,
            validate_constraints=False,
        )
        new.append(obj)
        saved.add(row.fingerprint)
    created_rows = InvestmentTransaction.objects.bulk_create(new, batch_size=500)
    audit.record_many(actor, batch.user, "create", created_rows)
    created = len(created_rows)
    batch.investment_rows.all().delete()
    batch = services.update(
        actor,
        batch,
        status=BatchStatus.COMMITTED,
        committed_count=created,
        committed_at=timezone.now(),
    )
    derive.rebuild(actor, batch.account)
    return batch
