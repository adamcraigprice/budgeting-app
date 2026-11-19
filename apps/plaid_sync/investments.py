"""Investments: today's holdings snapshot and investment transactions for an item with
Plaid's Investments product.

/investments/transactions/get reads a date range in offset pages, with no cursor. Rows are
saved by Plaid's ID, so a run cut short (time) is simply repeated next time; the item's
`investments_synced_through` only moves on once a whole range has been read, and the next
range starts a week before it to catch late changes.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.banking import services as banking_services
from apps.banking.models import (
    INVESTMENT_GROUPS,
    Account,
    AccountGroup,
    InvestmentType,
    SecurityType,
)
from apps.core import services
from apps.core.money import Currency
from apps.imports.cleaning import collapse, strip_identifiers

from . import client
from .models import HoldingsStatus

PRODUCT = "investments"
# Plaid keeps up to 24 months.
HISTORY_DAYS = 730
OVERLAP = timedelta(days=7)
# Plaid errors that mean "nothing to read (yet)" rather than a failure.
NOTHING_YET = {
    "PRODUCT_NOT_READY",
    "NO_INVESTMENT_ACCOUNTS",
    "PRODUCTS_NOT_SUPPORTED",
    "ADDITIONAL_CONSENT_REQUIRED",
}
# The subset of those that mean Plaid won't give this item's holdings.
UNAVAILABLE = {"PRODUCTS_NOT_SUPPORTED", "ADDITIONAL_CONSENT_REQUIRED"}
CONTRIBUTION_SUBTYPES = {"contribution", "deposit"}
CENT = Decimal("0.01")
EIGHT_PLACES = Decimal("0.00000001")

SECURITY_TYPES = {
    "equity": SecurityType.EQUITY,
    "etf": SecurityType.ETF,
    "mutual fund": SecurityType.MUTUAL_FUND,
    "fixed income": SecurityType.FIXED_INCOME,
    "cash": SecurityType.CASH,
    "cryptocurrency": SecurityType.CRYPTO,
    "derivative": SecurityType.DERIVATIVE,
}


@dataclass
class InvestmentResult:
    # Accounts given today's holdings.
    holdings: int = 0
    added: int = 0
    updated: int = 0
    skipped: int = 0
    # True once the whole date range has been read (or there's nothing to read).
    caught_up: bool = False


def has_investments(item):
    return PRODUCT in (item.products or [])


def sync_investments(actor, item, budget):
    """Saves today's holdings, then reads investment transactions while the budget lasts.
    Raises client.Unreachable and client.PlaidError, except the errors that mean there's
    nothing to read yet. Returns an InvestmentResult."""
    services.check_can_write(actor, item.user)
    result = InvestmentResult()
    if not has_investments(item):
        _set_status(actor, item, HoldingsStatus.UNAVAILABLE)
        result.caught_up = True
        return result
    run = _Run(actor, item, result)
    try:
        try:
            run.holdings()
        except client.PlaidError as error:
            if error.code in UNAVAILABLE:
                _set_status(actor, item, HoldingsStatus.UNAVAILABLE)
            raise
        _set_status(actor, item, HoldingsStatus.OK)
        run.transactions(budget)
    except client.PlaidError as error:
        if error.code not in NOTHING_YET:
            raise
        result.caught_up = True
    return result


def _set_status(actor, item, status):
    if item.holdings_status != status:
        services.update(actor, item, holdings_status=status)


def is_contribution(account, plaid_transaction):
    """Cash put into a registered account (TFSA, FHSA, RRSP): Plaid's cash rows of subtype
    contribution or deposit. Transfers in from another institution aren't counted."""
    return (
        account.group == AccountGroup.REGISTERED
        and plaid_transaction.type == InvestmentType.CASH
        and plaid_transaction.subtype in CONTRIBUTION_SUBTYPES
    )


def _text(value, length):
    return collapse(strip_identifiers(value or ""))[:length].strip()


class _Run:
    def __init__(self, actor, item, result):
        self.actor = actor
        self.item = item
        self.result = result
        self.today = timezone.localdate()
        self.accounts = {
            account.plaid_account_id: account
            for account in Account.objects.filter(user=item.user_id, plaid_item=item)
        }
        self.securities = {}

    def _security(self, plaid_securities, security_id):
        """The saved Security for Plaid's ID (saved on first use in this run), or None."""
        if not security_id:
            return None
        if security_id not in self.securities:
            plaid_security = plaid_securities.get(security_id)
            if plaid_security is None:
                return None
            self.securities[security_id] = banking_services.save_security(
                self.actor,
                self.item.user,
                security_id,
                name=_text(plaid_security.name, 200),
                ticker=_text(plaid_security.ticker, 30),
                type=SECURITY_TYPES.get(plaid_security.type, SecurityType.OTHER),
                is_cash_equivalent=plaid_security.is_cash_equivalent,
            )
        return self.securities[security_id]

    def holdings(self):
        answer = client.get_holdings(self.item.credentials, self.item.access_token)
        plaid_securities = {each.security_id: each for each in answer.securities}
        by_account = defaultdict(list)
        for holding in answer.holdings:
            by_account[holding.account_id].append(holding)
        with transaction.atomic():
            for account_id in answer.account_ids:
                account = self.accounts.get(account_id)
                # Plaid lists every account; a cash or debt account holding nothing is left.
                if account is None or (
                    account.group not in INVESTMENT_GROUPS and not by_account[account_id]
                ):
                    continue
                rows = self._holding_rows(plaid_securities, by_account[account_id])
                banking_services.replace_holdings(self.actor, account, self.today, rows)
                self.result.holdings += 1

    def _holding_rows(self, plaid_securities, holdings):
        """One row per security (lots of the same security are added together). Holdings in
        a currency the app doesn't keep, of an unknown security, or of a security already
        held in another currency are skipped."""
        rows = {}
        for holding in holdings:
            security = self._security(plaid_securities, holding.security_id)
            row = rows.get(security.pk) if security else None
            if (
                security is None
                or holding.currency not in Currency.values
                or (row and row["currency"] != holding.currency)
            ):
                self.result.skipped += 1
            elif row:
                row["quantity"] += holding.quantity
                row["value"] += holding.value
                # A lot without a cost basis leaves the security's total unknown.
                if row["book_cost"] is not None and holding.cost_basis is not None:
                    row["book_cost"] += holding.cost_basis
                else:
                    row["book_cost"] = None
            else:
                rows[security.pk] = {
                    "security": security,
                    "quantity": holding.quantity,
                    "price": holding.price,
                    "value": holding.value,
                    "currency": holding.currency,
                    "book_cost": holding.cost_basis,
                }
        for row in rows.values():
            row["quantity"] = row["quantity"].quantize(EIGHT_PLACES)
            row["value"] = row["value"].quantize(CENT)
            if row["book_cost"] is not None:
                row["book_cost"] = row["book_cost"].quantize(CENT)
            if row["price"] is not None:
                row["price"] = row["price"].quantize(EIGHT_PLACES)
        return list(rows.values())

    def transactions(self, budget):
        synced_through = self.item.investments_synced_through
        start = (
            synced_through - OVERLAP
            if synced_through
            else self.today - timedelta(days=HISTORY_DAYS)
        )
        offset = 0
        while not budget.expired():
            page = client.get_investment_transactions(
                self.item.credentials, self.item.access_token, start, self.today, offset
            )
            plaid_securities = {each.security_id: each for each in page.securities}
            with transaction.atomic():
                for plaid_transaction in page.transactions:
                    self._save(plaid_securities, plaid_transaction)
            offset += len(page.transactions)
            if not page.transactions or offset >= page.total:
                services.update(self.actor, self.item, investments_synced_through=self.today)
                self.result.caught_up = True
                return

    def _save(self, plaid_securities, plaid_transaction):
        account = self.accounts.get(plaid_transaction.account_id)
        if (
            account is None
            or plaid_transaction.currency not in Currency.values
            or plaid_transaction.type not in InvestmentType.values
        ):
            self.result.skipped += 1
            return
        price = plaid_transaction.price
        _, created = banking_services.save_investment_transaction(
            self.actor,
            account,
            plaid_transaction.investment_transaction_id,
            date=plaid_transaction.date,
            security=self._security(plaid_securities, plaid_transaction.security_id),
            type=plaid_transaction.type,
            subtype=plaid_transaction.subtype[:40],
            quantity=plaid_transaction.quantity.quantize(EIGHT_PLACES),
            price=price.quantize(EIGHT_PLACES) if price is not None else None,
            # Plaid's positive is cash out of the account; ours is negative.
            amount=(-plaid_transaction.amount).quantize(CENT),
            fees=plaid_transaction.fees.quantize(CENT),
            currency=plaid_transaction.currency,
            description=_text(plaid_transaction.name, 200),
            is_contribution=is_contribution(account, plaid_transaction),
        )
        if created:
            self.result.added += 1
        else:
            self.result.updated += 1
