from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.plaid_sync import client
from apps.plaid_sync.models import PlaidCredentials, PlaidItem, Status

CLIENT_ID = "aaaaaaaaaaaaaaaaaaaa1234"
SECRET = "ssssssssssssssssssssssssssabcd"
NEW_CLIENT_ID = "bbbbbbbbbbbbbbbbbbbb5678"
NEW_SECRET = "ttttttttttttttttttttttttttwxyz"


CONSENT_EXPIRES = datetime(2027, 4, 1, tzinfo=UTC)


def plaid_account(account_id="acc-chq", **fields):
    values = {
        "account_id": account_id,
        "name": "Plaid Chequing",
        "official_name": "Plaid Gold Standard Chequing",
        "mask": "0000",
        "type": "depository",
        "subtype": "checking",
        "currency": "CAD",
    }
    return client.PlaidAccount(**(values | fields))


def item_info(**fields):
    values = {
        "institution_id": "ins_43",
        "institution_name": "Tartan-Dominion Bank of Canada",
        "products": ["investments", "transactions"],
        "consent_expires_at": CONSENT_EXPIRES,
    }
    return client.ItemInfo(**(values | fields))


def synced(transaction_id="txn-1", **fields):
    """A transaction as client.sync_transactions returns it (Plaid's sign: positive is out)."""
    values = {
        "transaction_id": transaction_id,
        "account_id": "acc-chq",
        "date": date(2026, 10, 20),
        "amount": Decimal("4.50"),
        "currency": "CAD",
        "pending": False,
        "pending_transaction_id": "",
        "description": "STARBUCKS #1234 TORONTO ON",
        "merchant_name": "Starbucks",
        "category_primary": "FOOD_AND_DRINK",
        "category_detailed": "FOOD_AND_DRINK_COFFEE",
        "category_confidence": "VERY_HIGH",
    }
    return client.SyncedTransaction(**(values | fields))


def plaid_security(security_id="sec-vfv", **fields):
    values = {
        "security_id": security_id,
        "name": "Vanguard S&P 500 Index ETF",
        "ticker": "VFV.TO",
        "type": "etf",
        "is_cash_equivalent": False,
    }
    return client.PlaidSecurity(**(values | fields))


def plaid_holding(account_id="acc-tfsa", security_id="sec-vfv", **fields):
    values = {
        "account_id": account_id,
        "security_id": security_id,
        "quantity": Decimal("10.5"),
        "price": Decimal("150.25"),
        "value": Decimal("1577.625"),
        "currency": "CAD",
    }
    return client.PlaidHolding(**(values | fields))


def holdings(account_ids=("acc-tfsa",), securities=None, rows=None):
    return client.Holdings(
        account_ids=list(account_ids),
        securities=[plaid_security()] if securities is None else list(securities),
        holdings=[plaid_holding()] if rows is None else list(rows),
    )


def plaid_investment(investment_transaction_id="inv-1", **fields):
    """An investment transaction as the client returns it (Plaid's sign: positive is cash
    out)."""
    values = {
        "investment_transaction_id": investment_transaction_id,
        "account_id": "acc-tfsa",
        "security_id": "sec-vfv",
        "date": date(2026, 10, 1),
        "name": "BUY VFV 10 @ 150.00",
        "type": "buy",
        "subtype": "buy",
        "quantity": Decimal("10"),
        "price": Decimal("150"),
        "amount": Decimal("1504.99"),
        "fees": Decimal("4.99"),
        "currency": "CAD",
    }
    return client.PlaidInvestmentTransaction(**(values | fields))


def investment_page(transactions=(), securities=None, total=None):
    transactions = list(transactions)
    return client.InvestmentTransactionsPage(
        securities=[plaid_security()] if securities is None else list(securities),
        transactions=transactions,
        total=len(transactions) if total is None else total,
    )


def sync_page(added=(), modified=(), removed=(), next_cursor="cursor-1", has_more=False, **fields):
    values = {"update_status": "HISTORICAL_UPDATE_COMPLETE"} | fields
    return client.SyncPage(
        added=list(added),
        modified=list(modified),
        removed=list(removed),
        next_cursor=next_cursor,
        has_more=has_more,
        **values,
    )


@dataclass
class FakePlaid:
    """Stands in for the client's functions. `status` is what validate answers (or an
    exception to raise); `remove_errors` maps an access token to an exception; `errors` maps a
    function name (link_token, update_token, exchange, accounts) to an exception it raises;
    `accounts` is what get_accounts lists."""

    status: object = Status.CONNECTED
    remove_errors: dict = field(default_factory=dict)
    errors: dict = field(default_factory=dict)
    info: client.ItemInfo = field(default_factory=item_info)
    accounts: list = field(default_factory=lambda: [plaid_account()])
    validated: list = field(default_factory=list)
    removed: list = field(default_factory=list)
    link_tokens: list = field(default_factory=list)
    update_tokens: list = field(default_factory=list)
    exchanged: list = field(default_factory=list)
    account_calls: list = field(default_factory=list)
    # What sync_transactions answers, in order: a SyncPage or an exception to raise. Once
    # they're used up, it answers an empty page that keeps the cursor.
    sync_pages: list = field(default_factory=list)
    sync_calls: list = field(default_factory=list)
    # What get_holdings answers (or an exception to raise); nothing held by default.
    holdings: object = field(default_factory=lambda: holdings((), (), ()))
    holdings_calls: list = field(default_factory=list)
    # What get_investment_transactions answers, in order (pages or exceptions); an empty
    # page once they're used up.
    investment_pages: list = field(default_factory=list)
    investment_calls: list = field(default_factory=list)
    # What get_webhook_verification_key answers, by kid (a WebhookKey or an exception);
    # an unknown kid gets Plaid's INVALID_INPUT error.
    webhook_keys: dict = field(default_factory=dict)
    webhook_key_calls: list = field(default_factory=list)
    # What get_update_status answers (or an exception to raise); Plaid hasn't said by default.
    update_status: object = field(default_factory=client.UpdateStatus)
    update_status_calls: list = field(default_factory=list)
    # What get_institution_status answers (or an exception to raise); no report by default.
    institution_status: object = field(default_factory=client.InstitutionStatus)
    institution_status_calls: list = field(default_factory=list)

    def _maybe_fail(self, name):
        if name in self.errors:
            raise self.errors[name]

    def validate(self, environment, client_id, secret):
        self.validated.append((environment, client_id, secret))
        if isinstance(self.status, Exception):
            raise self.status
        return self.status

    def remove_item(self, credentials, access_token):
        error = self.remove_errors.get(access_token)
        if error:
            raise error
        self.removed.append((credentials.client_id, credentials.secret, access_token))

    def create_link_token(self, credentials, client_user_id, webhook=""):
        self._maybe_fail("link_token")
        self.link_tokens.append((credentials.client_id, client_user_id, webhook))
        return "link-sandbox-fake"

    def create_update_link_token(self, credentials, client_user_id, access_token, webhook=""):
        self._maybe_fail("update_token")
        self.update_tokens.append((credentials.client_id, client_user_id, access_token, webhook))
        return "link-sandbox-update"

    def exchange_public_token(self, credentials, public_token):
        self._maybe_fail("exchange")
        self.exchanged.append((credentials.client_id, public_token))
        n = len(self.exchanged)
        return client.LinkedItem(item_id=f"item-new-{n}", access_token=f"access-sandbox-new-{n}")

    def get_accounts(self, credentials, access_token):
        self._maybe_fail("accounts")
        self.account_calls.append((credentials.client_id, access_token))
        return self.info, list(self.accounts)

    def get_update_status(self, credentials, access_token):
        self.update_status_calls.append((credentials.client_id, access_token))
        if isinstance(self.update_status, Exception):
            raise self.update_status
        return self.update_status

    def get_institution_status(self, credentials, institution_id):
        self.institution_status_calls.append((credentials.client_id, institution_id))
        if isinstance(self.institution_status, Exception):
            raise self.institution_status
        return self.institution_status

    def sync_transactions(self, credentials, access_token, cursor=""):
        self.sync_calls.append((credentials.client_id, access_token, cursor))
        if not self.sync_pages:
            return sync_page(next_cursor=cursor or "cursor-0")
        answer = self.sync_pages.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def get_holdings(self, credentials, access_token):
        self.holdings_calls.append((credentials.client_id, access_token))
        if isinstance(self.holdings, Exception):
            raise self.holdings
        return self.holdings

    def get_investment_transactions(self, credentials, access_token, start, end, offset=0):
        self.investment_calls.append((credentials.client_id, access_token, start, end, offset))
        if not self.investment_pages:
            return investment_page()
        answer = self.investment_pages.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def get_webhook_verification_key(self, credentials, key_id):
        self.webhook_key_calls.append((credentials.client_id, key_id))
        answer = self.webhook_keys.get(key_id)
        if answer is None:
            raise client.PlaidError("INVALID_INPUT", "INVALID_WEBHOOK_VERIFICATION_KEY_ID")
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def fake_plaid(monkeypatch):
    fake = FakePlaid()
    for name in (
        "validate",
        "remove_item",
        "create_link_token",
        "create_update_link_token",
        "exchange_public_token",
        "get_accounts",
        "get_update_status",
        "get_institution_status",
        "sync_transactions",
        "get_holdings",
        "get_investment_transactions",
        "get_webhook_verification_key",
    ):
        monkeypatch.setattr(client, name, getattr(fake, name))
    return fake


def make_credentials(user, environment="sandbox", client_id=CLIENT_ID, secret=SECRET, **fields):
    fields.setdefault("status", Status.CONNECTED)
    return PlaidCredentials.objects.create(
        user=user,
        environment=environment,
        client_id=client_id,
        secret=secret,
        validated_at=timezone.now(),
        **fields,
    )


def make_item(credentials, n=1):
    return PlaidItem.objects.create(
        user=credentials.user,
        credentials=credentials,
        item_id=f"item-{credentials.pk}-{n}",
        access_token=f"access-sandbox-token-{n}",
        institution_name=f"Bank {n}",
    )
