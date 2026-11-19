"""Derived holdings (Milestone 12, docs/features/brokerage-activity-import.md): an investment
account's holdings worked out by replaying its imported activity ledger, wealth-sleuth's
approach (its refresh_holdings.py and spinoffs.py), for accounts Plaid gives no holdings for.

The replay, per security, oldest first (inflows before outflows on the same day):
- a buy adds its shares and its cost (the cash paid, commission included);
- a sell, or a transfer out, removes shares at the average cost;
- a transfer in adds shares with no cost (the ledger doesn't say what they cost), and is
  reported, unless it's a known spinoff receipt;
- a split (a transfer with subtype split or spinoff and no cash) changes the share count but not
  the total cost, and scales the last trade price to match;
- a spinoff in SPINOFFS moves part of the parent's cost to the child.
Cash is the sum of every row's cash amount, per currency.

Each security is valued at its last trade price (no live prices), so the snapshot is dated the
last activity. The replay never invents shares: a sell larger than the shares held, a transfer in
with no cost, a position that ends below zero, a security with no trade price and cash below zero
are reported as issues for the account page. Money is Decimal throughout.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from django.db import transaction

from apps.core import services

from .models import (
    HoldingSnapshot,
    HoldingSource,
    InvestmentTransaction,
    InvestmentType,
    Security,
    SecurityType,
)
from .services import can_enter_holdings, replace_holdings

ZERO = Decimal(0)
CENT = Decimal("0.01")
EIGHT_PLACES = Decimal("0.00000001")
SPLIT_SUBTYPES = frozenset({"split", "spinoff"})


@dataclass(frozen=True)
class Spinoff:
    """A spinoff: `ratio` child shares per parent share; `child_share` of the parent's cost
    just before the receipt moves to the child. A receipt counts within `window_days` of the
    event and when its share count is within 5% of the ratio."""

    parent: str
    child: str
    date: date
    ratio: Decimal
    child_share: Decimal
    window_days: int = 60


# Known spinoffs (add new events here). TC Energy -> South Bow, 2024-10-01: 0.2 SOBO per TRP
# share, 9% of TRP's cost moves to SOBO (TC Energy's Canadian ACB notice, IRS Form 8937).
SPINOFFS = (
    Spinoff(
        parent="TRP",
        child="SOBO",
        date=date(2024, 10, 1),
        ratio=Decimal("0.2"),
        child_share=Decimal("0.09"),
    ),
)
RATIO_TOLERANCE = Decimal("0.05")


@dataclass
class Position:
    """One security's replayed position in the account."""

    security: Security
    quantity: Decimal = ZERO
    cost: Decimal = ZERO
    price: Decimal | None = None
    currency: str = ""

    @property
    def value(self):
        if self.price is None:
            return None
        return (self.quantity * self.price).quantize(CENT)


@dataclass
class Replay:
    """What the ledger adds up to: the last activity date, positions by security ID, cash by
    currency and the issues found (security label or None for cash, message)."""

    date: date | None = None
    positions: dict = field(default_factory=dict)
    cash: dict = field(default_factory=dict)
    issues: list = field(default_factory=list)

    def warn(self, security, message):
        issue = (str(security) if security else None, message)
        if issue not in self.issues:
            self.issues.append(issue)

    def holdings(self):
        """The positions still held, largest first, then cash per currency, as dicts of
        security, quantity, price, value, currency and book_cost (cash securities are added by
        `rebuild`)."""
        rows = []
        for position in self.positions.values():
            if position.quantity <= 0:
                continue
            book_cost = position.cost.quantize(CENT)
            value = position.value
            rows.append(
                {
                    "security": position.security,
                    "quantity": position.quantity.quantize(EIGHT_PLACES),
                    "price": position.price,
                    # No trade price: valued at its book cost (reported as an issue).
                    "value": book_cost if value is None else value,
                    "currency": position.currency,
                    "book_cost": book_cost,
                }
            )
        rows.sort(key=lambda row: (-row["value"], str(row["security"])))
        return rows


def ledger(account):
    """The account's imported activity rows (Plaid's own investment rows are left out, so the
    same trade from Plaid and from a file never counts twice)."""
    return (
        InvestmentTransaction.objects.filter(
            account=account,
            plaid_investment_transaction_id__startswith=InvestmentTransaction.IMPORT_PREFIX,
        )
        .select_related("security")
        .order_by("date", "created_at", "pk")
    )


def _is_split(row):
    return row.type == InvestmentType.TRANSFER and row.subtype in SPLIT_SUBTYPES and not row.amount


def _moves_shares(row):
    return row.security_id is not None and row.type in {
        InvestmentType.BUY,
        InvestmentType.SELL,
        InvestmentType.TRANSFER,
    }


def _order(row):
    # Inflows first on the same day, so a same-day buy and sell don't look like an oversell.
    return (row.date, 0 if row.quantity > 0 else 1)


def _symbol(security):
    from apps.imports.parsers.activity import normalise_symbol

    return normalise_symbol(security.ticker)


class _Stream:
    """Replays one security's rows into a Position, with an optional spinoff hook: `scale`
    (date, factor) multiplies the cost held when the replay reaches that date; `receipts` maps
    row IDs to the cost they bring in."""

    def __init__(self, security, replay=None, scale=None, receipts=None):
        self.position = Position(security)
        self.replay = replay
        self.scale = scale
        self.receipts = receipts or {}

    def warn(self, message):
        if self.replay is not None:
            self.replay.warn(self.position.security, message)

    def _apply_scale(self):
        if self.scale:
            self.position.cost *= self.scale[1]
            self.scale = None

    def step(self, row):
        p = self.position
        if self.scale and row.date >= self.scale[0]:
            self._apply_scale()
        quantity = row.quantity
        if row.type == InvestmentType.BUY:
            quantity = abs(quantity)
            cost = -row.amount if row.amount < 0 else quantity * (row.price or ZERO) + row.fees
            p.quantity += quantity
            p.cost += cost
        elif _is_split(row) and row.pk not in self.receipts:
            before = p.quantity
            p.quantity += quantity
            if before > 0 and p.quantity > 0 and p.price is not None:
                p.price = (p.price * before / p.quantity).quantize(EIGHT_PLACES)
            if before <= 0 and quantity > 0:
                self.warn(f"Shares arrived on {row.date} with nothing held before: no cost.")
        elif quantity > 0:  # a transfer in, or a spinoff receipt
            if row.pk in self.receipts:
                p.cost += self.receipts[row.pk]
            else:
                self.warn(f"Transfer in on {row.date} has no cost, so the book cost is too low.")
            p.quantity += quantity
        elif quantity < 0:  # a sell or a transfer out, at average cost
            out = -quantity
            if out > p.quantity:
                self.warn(
                    f"Sold or moved out more than was held on {row.date}: older activity "
                    "may be missing."
                )
            if p.quantity > 0:
                p.cost -= p.cost * min(out, p.quantity) / p.quantity
            p.quantity -= out
        if p.quantity <= 0:
            p.cost = ZERO
        if row.type in {InvestmentType.BUY, InvestmentType.SELL} and row.price:
            p.price = row.price
        if row.type in {InvestmentType.BUY, InvestmentType.SELL} or not p.currency:
            p.currency = row.currency

    def finish(self):
        self._apply_scale()
        return self.position


def _spinoff_hooks(streams, replay):
    """(scales, receipts): for each known spinoff whose parent and child the account holds,
    the parent's cost factor from the receipt date, and the cost each child receipt brings."""
    scales, receipts = {}, {}
    by_symbol = {_symbol(rows[0].security): (sid, rows) for sid, rows in streams.items()}
    for spinoff in SPINOFFS:
        if spinoff.parent not in by_symbol or spinoff.child not in by_symbol:
            continue
        parent_id, parent_rows = by_symbol[spinoff.parent]
        _child_id, child_rows = by_symbol[spinoff.child]
        found = [
            row
            for row in child_rows
            if row.type == InvestmentType.TRANSFER
            and row.quantity > 0
            and not row.amount
            and abs((row.date - spinoff.date).days) <= spinoff.window_days
        ]
        if not found:
            continue
        received = found[0].date
        child_quantity = sum((row.quantity for row in found), ZERO)
        before = _Stream(parent_rows[0].security)
        for row in parent_rows:
            if row.date < received:
                before.step(row)
        parent = before.finish()
        if parent.cost <= 0 or parent.quantity <= 0:
            continue
        expected = parent.quantity * spinoff.ratio
        if abs(expected - child_quantity) > expected * RATIO_TOLERANCE:
            replay.warn(
                parent.security,
                f"The {spinoff.child} spinoff shares don't match the {spinoff.parent} shares "
                "held, so no cost was moved.",
            )
            continue
        moved = parent.cost * spinoff.child_share
        scales[parent_id] = (received, 1 - spinoff.child_share)
        for row in found:
            receipts[row.pk] = moved * row.quantity / child_quantity
    return scales, receipts


def replay(rows):
    """Replays ledger rows (InvestmentTransactions, oldest first) into a Replay."""
    rows = sorted(rows, key=_order)
    result = Replay()
    streams = {}
    for row in rows:
        result.date = max(result.date, row.date) if result.date else row.date
        result.cash[row.currency] = result.cash.get(row.currency, ZERO) + row.amount
        if _moves_shares(row):
            streams.setdefault(row.security_id, []).append(row)
    scales, receipts = _spinoff_hooks(streams, result)
    for security_id, security_rows in streams.items():
        stream = _Stream(security_rows[0].security, result, scales.get(security_id), receipts)
        for row in security_rows:
            stream.step(row)
        position = stream.finish()
        result.positions[security_id] = position
        if position.quantity < 0:
            result.warn(
                position.security,
                f"Ends at {position.quantity.normalize()} shares, below zero, so it's left out: "
                "older activity may be missing.",
            )
        elif position.quantity > 0 and position.price is None:
            result.warn(position.security, "No trade price, so it's valued at its book cost.")
    for currency, total in sorted(result.cash.items()):
        if total < 0:
            result.warn(
                None,
                f"Cash in {currency} is below zero ({total} {currency}): deposits or older "
                "activity may be missing.",
            )
    return result


def cash_security(actor, user, currency):
    """The user's cash security for derived holdings in `currency`."""
    key = f"{Security.MANUAL_PREFIX}cash-{currency.lower()}"
    existing = Security.objects.filter(user=user, plaid_security_id=key).first()
    if existing:
        return existing
    return services.create(
        actor,
        Security,
        user=user,
        plaid_security_id=key,
        name=f"Cash ({currency})",
        ticker="",
        type=SecurityType.CASH,
        is_cash_equivalent=True,
    )


@transaction.atomic
def rebuild(actor, account):
    """Replaces the account's derived holdings with one snapshot from its ledger, dated the
    last activity (replacing whatever that day held, as any later save does). Older derived
    snapshots are deleted, so no ledger (after an undo) leaves none. Does nothing when the
    account's holdings come from Plaid. Returns the Replay, or None when skipped."""
    services.check_can_write(actor, account.user)
    if not can_enter_holdings(account):
        return None
    result = replay(ledger(account))
    holdings = result.holdings()
    for currency, total in sorted(result.cash.items()):
        if total:
            holdings.append(
                {
                    "security": cash_security(actor, account.user, currency),
                    "quantity": total,
                    "price": Decimal(1),
                    "value": total,
                    "currency": currency,
                    "book_cost": total,
                }
            )
    stale = HoldingSnapshot.objects.filter(account=account, source=HoldingSource.DERIVED)
    if holdings:
        stale = stale.exclude(date=result.date)
    for row in stale:
        services.delete(actor, row)
    if holdings:
        replace_holdings(
            actor,
            account,
            result.date,
            [{**row, "source": HoldingSource.DERIVED} for row in holdings],
        )
    return result
