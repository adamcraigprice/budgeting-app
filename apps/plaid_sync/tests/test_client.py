import json
from datetime import UTC, date, datetime
from decimal import Decimal

import plaid
import pytest
import urllib3
from plaid.model.accounts_get_response import AccountsGetResponse
from plaid.model.investments_holdings_get_response import InvestmentsHoldingsGetResponse
from plaid.model.investments_transactions_get_response import (
    InvestmentsTransactionsGetResponse,
)
from plaid.model.transactions_sync_response import TransactionsSyncResponse
from plaid.model.webhook_verification_key_get_response import (
    WebhookVerificationKeyGetResponse,
)

from apps.plaid_sync import client
from apps.plaid_sync.models import PlaidCredentials, Status

from .conftest import CLIENT_ID, SECRET


class FakeApi:
    """Records each call and answers with `result` (or raises it)."""

    def __init__(self, result=None):
        self.result = result
        self.calls = []

    def _answer(self, name, request, **kwargs):
        self.calls.append((name, request, kwargs))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result or {}

    def institutions_get(self, request, **kwargs):
        return self._answer("institutions_get", request, **kwargs)

    def item_remove(self, request, **kwargs):
        return self._answer("item_remove", request, **kwargs)

    def link_token_create(self, request, **kwargs):
        return self._answer("link_token_create", request, **kwargs)

    def item_public_token_exchange(self, request, **kwargs):
        return self._answer("item_public_token_exchange", request, **kwargs)

    def item_get(self, request, **kwargs):
        return self._answer("item_get", request, **kwargs)

    def institutions_get_by_id(self, request, **kwargs):
        return self._answer("institutions_get_by_id", request, **kwargs)

    def accounts_get(self, request, **kwargs):
        return self._answer("accounts_get", request, **kwargs)

    def transactions_sync(self, request, **kwargs):
        return self._answer("transactions_sync", request, **kwargs)

    def investments_holdings_get(self, request, **kwargs):
        return self._answer("investments_holdings_get", request, **kwargs)

    def investments_transactions_get(self, request, **kwargs):
        return self._answer("investments_transactions_get", request, **kwargs)

    def webhook_verification_key_get(self, request, **kwargs):
        return self._answer("webhook_verification_key_get", request, **kwargs)


class RawAnswer:
    """What plaid-python returns with `_preload_content=False`: the body, unparsed."""

    def __init__(self, data):
        self.data = json.dumps(data).encode()


def plaid_response(model, data):
    """`data` parsed into plaid-python's own response model, as a real answer would be."""

    class Raw:
        def __init__(self):
            self.data = json.dumps(data)

        def getheader(self, name, default=None):
            return "application/json"

    api_client = plaid.ApiClient(plaid.Configuration(host=plaid.Environment.Sandbox))
    return api_client.deserialize(Raw(), (model,), True)


ACCOUNTS_ANSWER = {
    "accounts": [
        {
            "account_id": "acc-1",
            "balances": {
                "available": 100,
                "current": 110,
                "limit": None,
                "iso_currency_code": "CAD",
                "unofficial_currency_code": None,
            },
            "mask": "0000",
            "name": "Plaid Checking",
            "official_name": "Plaid Gold Standard 0% Interest Checking",
            "type": "depository",
            "subtype": "checking",
        },
        {
            "account_id": "acc-2",
            "balances": {
                "available": None,
                "current": 5,
                "limit": None,
                "iso_currency_code": None,
                "unofficial_currency_code": "BTC",
            },
            "mask": None,
            "name": "Crypto",
            "official_name": None,
            "type": "investment",
            "subtype": None,
        },
    ],
    "item": {
        "item_id": "item-1",
        "institution_id": "ins_43",
        "institution_name": "Tartan-Dominion Bank of Canada",
        "webhook": "",
        "error": None,
        "available_products": ["balance"],
        "billed_products": ["transactions"],
        "products": ["transactions", "investments"],
        "consent_expiration_time": "2027-04-01T00:00:00Z",
        "update_type": "background",
    },
    "request_id": "req-1",
}


def plaid_error(status, error_type="INVALID_INPUT", code="INVALID_API_KEYS"):
    error = plaid.ApiException(status=status, reason="Bad Request")
    error.body = json.dumps(
        {"error_type": error_type, "error_code": code, "error_message": "not kept"}
    )
    return error


@pytest.fixture
def api(monkeypatch):
    fake = FakeApi()
    environments = []

    def build(environment):
        environments.append(environment)
        return fake

    monkeypatch.setattr(client, "_api", build)
    fake.environments = environments
    return fake


def test_validate_connected_sends_the_users_keys(api):
    assert client.validate("sandbox", CLIENT_ID, SECRET) == Status.CONNECTED
    name, request, kwargs = api.calls[0]
    assert name == "institutions_get"
    assert request.client_id == CLIENT_ID
    assert request.secret == SECRET
    assert [str(code) for code in request.country_codes] == ["CA"]
    assert kwargs["_request_timeout"] == client.TIMEOUT_SECONDS
    assert api.environments == ["sandbox"]


def test_validate_invalid_keys(api):
    api.result = plaid_error(400, "INVALID_API_KEYS", "INVALID_API_KEYS")
    assert client.validate("sandbox", CLIENT_ID, SECRET) == Status.INVALID


def test_validate_sandbox_only_when_production_is_unauthorized(api):
    api.result = plaid_error(400, "INVALID_API_KEYS", "UNAUTHORIZED_ENVIRONMENT")
    assert client.validate("production", CLIENT_ID, SECRET) == Status.SANDBOX_ONLY
    assert api.environments == ["production"]


@pytest.mark.parametrize(
    "error",
    [
        plaid_error(500, "API_ERROR", "INTERNAL_SERVER_ERROR"),
        plaid_error(429, "RATE_LIMIT_EXCEEDED", "RATE_LIMIT"),
        plaid.ApiException(status=502, reason="Bad Gateway"),
        urllib3.exceptions.MaxRetryError(None, "/institutions/get"),
        TimeoutError(),
    ],
)
def test_validate_unreachable(api, error):
    api.result = error
    with pytest.raises(client.Unreachable):
        client.validate("sandbox", CLIENT_ID, SECRET)


def test_remove_item_uses_the_credentials_that_made_it(api):
    credentials = PlaidCredentials(environment="production", client_id=CLIENT_ID, secret=SECRET)
    client.remove_item(credentials, "access-production-xyz")
    name, request, _ = api.calls[0]
    assert name == "item_remove"
    assert (request.client_id, request.secret) == (CLIENT_ID, SECRET)
    assert request.access_token == "access-production-xyz"
    assert api.environments == ["production"]


def test_remove_item_refused_keeps_only_type_and_code(api):
    api.result = plaid_error(400, "ITEM_ERROR", "ITEM_NOT_FOUND")
    credentials = PlaidCredentials(environment="sandbox", client_id=CLIENT_ID, secret=SECRET)
    with pytest.raises(client.PlaidError) as raised:
        client.remove_item(credentials, "access-sandbox-xyz")
    assert raised.value.code == "ITEM_NOT_FOUND"
    assert raised.value.error_type == "ITEM_ERROR"
    assert "not kept" not in str(raised.value)
    assert raised.value.__cause__ is None


def test_real_api_honours_the_proxy(monkeypatch):
    # Undo the root conftest's guard for this one test: building the client makes no request.
    monkeypatch.undo()
    for name in ("https_proxy", "no_proxy"):  # lowercase wins over uppercase
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.test:3128")
    monkeypatch.setenv("NO_PROXY", "localhost")
    api = client._api("sandbox")
    config = api.api_client.configuration
    assert config.host == plaid.Environment.Sandbox
    assert config.proxy == "http://proxy.test:3128"
    assert config.no_proxy == "localhost"


def sandbox_credentials():
    return PlaidCredentials(environment="sandbox", client_id=CLIENT_ID, secret=SECRET)


def test_link_token_asks_for_read_only_products_two_years_and_canada(api):
    api.result = {"link_token": "link-sandbox-abc"}
    token = client.create_link_token(
        sandbox_credentials(), "user-uuid", "https://budget.example.com/plaid/webhook/"
    )
    assert token == "link-sandbox-abc"
    name, request, kwargs = api.calls[0]
    assert name == "link_token_create"
    assert (request.client_id, request.secret) == (CLIENT_ID, SECRET)
    assert request.user.client_user_id == "user-uuid"
    assert [str(p) for p in request.products] == ["transactions"]
    assert [str(p) for p in request.optional_products] == ["investments"]
    assert [str(code) for code in request.country_codes] == ["CA"]
    assert request.transactions.days_requested == 730
    assert request.webhook == "https://budget.example.com/plaid/webhook/"
    assert request.language == "en"
    assert kwargs["_request_timeout"] == client.TIMEOUT_SECONDS


def test_link_token_without_a_webhook_leaves_it_out(api):
    api.result = {"link_token": "link-sandbox-abc"}
    client.create_link_token(sandbox_credentials(), "user-uuid")
    assert "webhook" not in api.calls[0][1]


def test_update_link_token_opens_the_existing_item_without_products(api):
    api.result = {"link_token": "link-sandbox-upd"}
    token = client.create_update_link_token(
        sandbox_credentials(),
        "user-uuid",
        "access-sandbox-1",
        "https://budget.example.com/plaid/webhook/",
    )
    assert token == "link-sandbox-upd"
    name, request, kwargs = api.calls[0]
    assert name == "link_token_create"
    assert (request.client_id, request.secret) == (CLIENT_ID, SECRET)
    assert request.access_token == "access-sandbox-1"
    assert request.user.client_user_id == "user-uuid"
    assert [str(code) for code in request.country_codes] == ["CA"]
    assert request.webhook == "https://budget.example.com/plaid/webhook/"
    for absent in ("products", "optional_products", "transactions"):
        assert absent not in request
    assert kwargs["_request_timeout"] == client.TIMEOUT_SECONDS


def test_update_link_token_without_a_webhook_leaves_it_out(api):
    api.result = {"link_token": "link-sandbox-upd"}
    client.create_update_link_token(sandbox_credentials(), "user-uuid", "access-sandbox-1")
    assert "webhook" not in api.calls[0][1]


def test_exchange_returns_the_item_and_access_token(api):
    api.result = {"item_id": "item-1", "access_token": "access-sandbox-1", "request_id": "r"}
    linked = client.exchange_public_token(sandbox_credentials(), "public-sandbox-1")
    assert linked == client.LinkedItem(item_id="item-1", access_token="access-sandbox-1")
    name, request, _ = api.calls[0]
    assert name == "item_public_token_exchange"
    assert request.public_token == "public-sandbox-1"
    assert (request.client_id, request.secret) == (CLIENT_ID, SECRET)


def test_exchange_refused(api):
    api.result = plaid_error(400, "INVALID_INPUT", "INVALID_PUBLIC_TOKEN")
    with pytest.raises(client.PlaidError) as raised:
        client.exchange_public_token(sandbox_credentials(), "public-sandbox-1")
    assert raised.value.code == "INVALID_PUBLIC_TOKEN"


def test_accounts_answer_is_a_complete_plaid_answer():
    plaid_response(AccountsGetResponse, ACCOUNTS_ANSWER)


def test_get_accounts_reads_plaids_answer_with_decimal_balances(api):
    answer = json.loads(json.dumps(ACCOUNTS_ANSWER))
    answer["accounts"][0]["balances"]["current"] = 0.1 + 0.2
    api.result = RawAnswer(answer)
    info, accounts = client.get_accounts(sandbox_credentials(), "access-sandbox-1")
    assert info == client.ItemInfo(
        institution_id="ins_43",
        institution_name="Tartan-Dominion Bank of Canada",
        products=["investments", "transactions"],
        consent_expires_at=datetime(2027, 4, 1, tzinfo=UTC),
    )
    assert accounts == [
        client.PlaidAccount(
            account_id="acc-1",
            name="Plaid Checking",
            official_name="Plaid Gold Standard 0% Interest Checking",
            mask="0000",
            type="depository",
            subtype="checking",
            currency="CAD",
            current=Decimal("0.30000000000000004"),
            available=Decimal(100),
        ),
        client.PlaidAccount(
            account_id="acc-2",
            name="Crypto",
            official_name="",
            mask="",
            type="investment",
            subtype="",
            currency="",
            current=Decimal(5),
            available=None,
        ),
    ]
    assert isinstance(accounts[0].current, Decimal)
    name, request, kwargs = api.calls[0]
    assert name == "accounts_get"
    assert (request.client_id, request.secret) == (CLIENT_ID, SECRET)
    assert request.access_token == "access-sandbox-1"
    assert kwargs["_request_timeout"] == client.TIMEOUT_SECONDS
    assert kwargs["_preload_content"] is False


def test_get_accounts_without_a_consent_expiry(api):
    answer = json.loads(json.dumps(ACCOUNTS_ANSWER))
    answer["item"]["consent_expiration_time"] = None
    api.result = RawAnswer(answer)
    info, _ = client.get_accounts(sandbox_credentials(), "access-sandbox-1")
    assert info.consent_expires_at is None


def plaid_security_answer(security_id, **fields):
    """A complete Plaid security."""
    values = {
        "security_id": security_id,
        "isin": "CA9229083032",
        "cusip": "922908303",
        "sedol": "BH4HKS3",
        "institution_security_id": None,
        "institution_id": None,
        "proxy_security_id": None,
        "name": "Vanguard S&P 500 Index ETF",
        "ticker_symbol": "VFV.TO",
        "is_cash_equivalent": False,
        "type": "etf",
        "subtype": "etf",
        "close_price": 150.25,
        "close_price_as_of": "2026-10-23",
        "update_datetime": None,
        "iso_currency_code": "CAD",
        "unofficial_currency_code": None,
        "market_identifier_code": "XTSE",
        "sector": None,
        "industry": None,
        "cfi_code": None,
        "figi": None,
        "option_contract": None,
        "fixed_income": None,
    }
    return values | fields


INVESTMENT_ACCOUNT = {
    "account_id": "acc-tfsa",
    "balances": {
        "available": None,
        "current": 1577.63,
        "limit": None,
        "iso_currency_code": "CAD",
        "unofficial_currency_code": None,
        "margin_loan_amount": None,
    },
    "mask": "4321",
    "name": "TFSA",
    "official_name": None,
    "type": "investment",
    "subtype": "tfsa",
}

HOLDINGS_ANSWER = {
    "accounts": [INVESTMENT_ACCOUNT, INVESTMENT_ACCOUNT | {"account_id": "acc-empty"}],
    "holdings": [
        {
            "account_id": "acc-tfsa",
            "security_id": "sec-vfv",
            "institution_price": 150.25,
            "institution_price_as_of": "2026-10-23",
            "institution_price_datetime": None,
            "institution_value": 1577.625,
            "cost_basis": 1400,
            "quantity": 10.5,
            "iso_currency_code": "CAD",
            "unofficial_currency_code": None,
            "vested_quantity": None,
            "vested_value": None,
        },
        {
            "account_id": "acc-tfsa",
            "security_id": "sec-cash",
            "institution_price": 1,
            "institution_price_as_of": None,
            "institution_price_datetime": None,
            "institution_value": 12.5,
            "cost_basis": None,
            "quantity": 12.5,
            "iso_currency_code": "CAD",
            "unofficial_currency_code": None,
            "vested_quantity": None,
            "vested_value": None,
        },
    ],
    "securities": [
        plaid_security_answer("sec-vfv"),
        plaid_security_answer(
            "sec-cash",
            isin=None,
            cusip=None,
            sedol=None,
            name="Canadian Dollar",
            ticker_symbol="CUR:CAD",
            is_cash_equivalent=True,
            type="cash",
            subtype=None,
        ),
    ],
    "item": ACCOUNTS_ANSWER["item"],
    "request_id": "req-1",
}


def test_holdings_answer_is_a_complete_plaid_answer():
    plaid_response(InvestmentsHoldingsGetResponse, HOLDINGS_ANSWER)


def test_get_holdings_keeps_only_what_the_app_needs_with_decimals(api):
    api.result = RawAnswer(HOLDINGS_ANSWER)
    answer = client.get_holdings(sandbox_credentials(), "access-sandbox-1")
    assert answer.account_ids == ["acc-tfsa", "acc-empty"]
    assert answer.securities[0] == client.PlaidSecurity(
        security_id="sec-vfv",
        name="Vanguard S&P 500 Index ETF",
        ticker="VFV.TO",
        type="etf",
        is_cash_equivalent=False,
    )
    assert answer.securities[1].is_cash_equivalent is True
    assert answer.holdings[0] == client.PlaidHolding(
        account_id="acc-tfsa",
        security_id="sec-vfv",
        quantity=Decimal("10.5"),
        price=Decimal("150.25"),
        value=Decimal("1577.625"),
        currency="CAD",
        cost_basis=Decimal("1400"),
    )
    assert answer.holdings[1].cost_basis is None
    assert isinstance(answer.holdings[1].price, Decimal)
    # ISIN, CUSIP and SEDOL never leave the client.
    kept = repr(answer)
    for identifier in ("CA9229083032", "922908303", "BH4HKS3"):
        assert identifier not in kept
    name, request, kwargs = api.calls[0]
    assert name == "investments_holdings_get"
    assert (request.client_id, request.secret) == (CLIENT_ID, SECRET)
    assert request.access_token == "access-sandbox-1"
    assert kwargs["_request_timeout"] == client.TIMEOUT_SECONDS
    assert kwargs["_preload_content"] is False


def plaid_investment_answer(investment_transaction_id, **fields):
    """A complete Plaid investment transaction."""
    values = {
        "investment_transaction_id": investment_transaction_id,
        "account_id": "acc-tfsa",
        "security_id": "sec-vfv",
        "date": "2026-10-01",
        "transaction_datetime": None,
        "name": "BUY VFV 10 @ 150.00",
        "quantity": 10,
        "amount": 1504.99,
        "price": 150,
        "fees": 4.99,
        "type": "buy",
        "subtype": "buy",
        "iso_currency_code": "CAD",
        "unofficial_currency_code": None,
        "cancel_transaction_id": None,
    }
    return values | fields


INVESTMENTS_ANSWER = {
    "item": ACCOUNTS_ANSWER["item"],
    "accounts": [INVESTMENT_ACCOUNT],
    "securities": [plaid_security_answer("sec-vfv")],
    "investment_transactions": [
        plaid_investment_answer("inv-1"),
        plaid_investment_answer(
            "inv-2",
            security_id=None,
            name="Contribution",
            quantity=0,
            amount=-500,
            price=1,
            fees=None,
            type="cash",
            subtype="contribution",
        ),
    ],
    "total_investment_transactions": 2,
    "request_id": "req-1",
}


def test_investments_answer_is_a_complete_plaid_answer():
    plaid_response(InvestmentsTransactionsGetResponse, INVESTMENTS_ANSWER)


def test_get_investment_transactions_keeps_only_what_the_app_needs(api):
    api.result = RawAnswer(INVESTMENTS_ANSWER)
    page = client.get_investment_transactions(
        sandbox_credentials(), "access-sandbox-1", date(2024, 10, 24), date(2026, 10, 24), 500
    )
    assert page.total == 2
    assert page.securities[0].security_id == "sec-vfv"
    buy, contribution = page.transactions
    assert buy == client.PlaidInvestmentTransaction(
        investment_transaction_id="inv-1",
        account_id="acc-tfsa",
        security_id="sec-vfv",
        date=date(2026, 10, 1),
        name="BUY VFV 10 @ 150.00",
        type="buy",
        subtype="buy",
        quantity=Decimal(10),
        price=Decimal(150),
        amount=Decimal("1504.99"),
        fees=Decimal("4.99"),
        currency="CAD",
    )
    assert isinstance(buy.amount, Decimal)
    assert (contribution.security_id, contribution.price, contribution.fees) == ("", 1, 0)
    assert (contribution.amount, contribution.subtype) == (Decimal(-500), "contribution")
    name, request, kwargs = api.calls[0]
    assert name == "investments_transactions_get"
    assert (request.client_id, request.secret) == (CLIENT_ID, SECRET)
    assert request.access_token == "access-sandbox-1"
    assert (request.start_date, request.end_date) == (date(2024, 10, 24), date(2026, 10, 24))
    assert (request.options.count, request.options.offset) == (500, 500)
    assert kwargs["_request_timeout"] == client.TIMEOUT_SECONDS
    assert kwargs["_preload_content"] is False


@pytest.mark.parametrize(
    ("error", "raised"),
    [
        (plaid_error(400, "ITEM_ERROR", "PRODUCT_NOT_READY"), client.PlaidError),
        (plaid_error(503, "API_ERROR", "PLANNED_MAINTENANCE"), client.Unreachable),
        (TimeoutError(), client.Unreachable),
    ],
)
def test_investment_calls_errors(api, error, raised):
    api.result = error
    with pytest.raises(raised):
        client.get_holdings(sandbox_credentials(), "access-sandbox-1")
    with pytest.raises(raised):
        client.get_investment_transactions(
            sandbox_credentials(), "access-sandbox-1", date(2026, 1, 1), date(2026, 10, 1)
        )


def plaid_transaction(transaction_id, **fields):
    """A complete /transactions/sync transaction, as Plaid sends it."""
    values = {
        "account_id": "acc-1",
        "account_owner": None,
        "amount": 12.34,
        "authorized_date": "2026-10-19",
        "authorized_datetime": None,
        "category": None,
        "category_id": None,
        "check_number": None,
        "counterparties": [
            {
                "name": "Jane Example",
                "type": "merchant",
                "logo_url": None,
                "website": None,
                "entity_id": None,
                "confidence_level": "LOW",
            }
        ],
        "date": "2026-10-20",
        "datetime": None,
        "iso_currency_code": "CAD",
        "location": {
            "address": "1 Example St",
            "city": "Toronto",
            "region": "ON",
            "postal_code": "M5V 1A1",
            "country": "CA",
            "lat": None,
            "lon": None,
            "store_number": "1234",
        },
        "logo_url": None,
        "merchant_entity_id": None,
        "merchant_name": "Starbucks",
        "name": "Starbucks",
        "original_description": "STARBUCKS #1234 TORONTO ON",
        "payment_channel": "in store",
        "payment_meta": {
            "by_order_of": None,
            "payee": "Jane Example",
            "payer": None,
            "payment_method": None,
            "payment_processor": None,
            "ppd_id": None,
            "reason": None,
            "reference_number": "REF123456789",
        },
        "pending": False,
        "pending_transaction_id": None,
        "personal_finance_category": {
            "primary": "FOOD_AND_DRINK",
            "detailed": "FOOD_AND_DRINK_COFFEE",
            "confidence_level": "VERY_HIGH",
        },
        "personal_finance_category_icon_url": "https://plaid-category-icons.plaid.com/x.png",
        "transaction_code": None,
        "transaction_id": transaction_id,
        "transaction_type": "place",
        "unofficial_currency_code": None,
        "website": None,
    }
    return values | fields


SYNC_ANSWER = {
    "accounts": [],
    "added": [
        plaid_transaction("txn-1", amount=0.1 + 0.2),
        plaid_transaction(
            "txn-2",
            amount=-1500,
            pending=True,
            original_description=None,
            name="Payroll",
            merchant_name=None,
            personal_finance_category=None,
            iso_currency_code=None,
            unofficial_currency_code="BTC",
        ),
    ],
    "modified": [plaid_transaction("txn-3", amount=7.25, pending_transaction_id="txn-0")],
    "removed": [{"transaction_id": "txn-9", "account_id": "acc-1"}],
    "next_cursor": "cursor-next",
    "has_more": True,
    "transactions_update_status": "HISTORICAL_UPDATE_COMPLETE",
    "request_id": "req-1",
}


def test_sync_answer_is_a_complete_plaid_answer():
    # The fake answer parses into plaid-python's own model, so it has every required field.
    plaid_response(TransactionsSyncResponse, SYNC_ANSWER)


def test_sync_transactions_keeps_only_what_the_app_needs_with_decimal_amounts(api):
    api.result = RawAnswer(SYNC_ANSWER)
    page = client.sync_transactions(sandbox_credentials(), "access-sandbox-1", "cursor-1")
    first, second = page.added
    assert first == client.SyncedTransaction(
        transaction_id="txn-1",
        account_id="acc-1",
        date=date(2026, 10, 20),
        amount=Decimal("0.30000000000000004"),
        currency="CAD",
        pending=False,
        pending_transaction_id="",
        description="STARBUCKS #1234 TORONTO ON",
        merchant_name="Starbucks",
        category_primary="FOOD_AND_DRINK",
        category_detailed="FOOD_AND_DRINK_COFFEE",
        category_confidence="VERY_HIGH",
    )
    assert isinstance(first.amount, Decimal)
    # Plaid's name stands in when it has no original description; another currency is "".
    assert (second.description, second.merchant_name, second.currency) == ("Payroll", "", "")
    assert (second.amount, second.pending, second.category_primary) == (Decimal(-1500), True, "")
    assert page.modified[0].amount == Decimal("7.25")
    assert page.modified[0].pending_transaction_id == "txn-0"
    assert page.removed == ["txn-9"]
    assert (page.next_cursor, page.has_more) == ("cursor-next", True)
    assert page.update_status == "HISTORICAL_UPDATE_COMPLETE"
    # Location, payment details and counterparties never leave the client.
    kept = repr(page)
    for secret in ("Jane Example", "REF123456789", "1 Example St", "M5V"):
        assert secret not in kept


def test_sync_transactions_request(api):
    api.result = RawAnswer(SYNC_ANSWER)
    client.sync_transactions(sandbox_credentials(), "access-sandbox-1", "cursor-1")
    name, request, kwargs = api.calls[0]
    assert name == "transactions_sync"
    assert (request.client_id, request.secret) == (CLIENT_ID, SECRET)
    assert request.access_token == "access-sandbox-1"
    assert request.cursor == "cursor-1"
    assert request.count == 500
    assert request.options.include_original_description is True
    assert request.options.include_personal_finance_category is True
    assert kwargs["_request_timeout"] == client.TIMEOUT_SECONDS
    assert kwargs["_preload_content"] is False


def test_sync_transactions_from_the_start_sends_no_cursor(api):
    api.result = RawAnswer(SYNC_ANSWER)
    client.sync_transactions(sandbox_credentials(), "access-sandbox-1")
    assert "cursor" not in api.calls[0][1]


@pytest.mark.parametrize(
    ("error", "raised"),
    [
        (plaid_error(400, "ITEM_ERROR", "ITEM_LOGIN_REQUIRED"), client.PlaidError),
        (plaid_error(500, "API_ERROR", "INTERNAL_SERVER_ERROR"), client.Unreachable),
        (TimeoutError(), client.Unreachable),
    ],
)
def test_sync_transactions_errors(api, error, raised):
    api.result = error
    with pytest.raises(raised):
        client.sync_transactions(sandbox_credentials(), "access-sandbox-1", "cursor-1")


WEBHOOK_KEY = {
    "alg": "ES256",
    "created_at": 1560466150,
    "crv": "P-256",
    "expired_at": None,
    "kid": "bfbd5111-8e33-4643-8ced-b2e642a72f3c",
    "kty": "EC",
    "use": "sig",
    "x": "hKXLGIjWvCBv-cP5euCTxl8g9GLG9zHo_3pO5NN1DwQ",
    "y": "shhexqPB7YffGn6fR6h2UhTSuCtPmfzQJ6ENVIoO4Ys",
}


def test_webhook_key_is_asked_for_with_the_owners_keys(api):
    api.result = plaid_response(
        WebhookVerificationKeyGetResponse, {"key": WEBHOOK_KEY, "request_id": "r"}
    )
    key = client.get_webhook_verification_key(sandbox_credentials(), WEBHOOK_KEY["kid"])
    assert key == client.WebhookKey(
        kid=WEBHOOK_KEY["kid"],
        alg="ES256",
        kty="EC",
        crv="P-256",
        x=WEBHOOK_KEY["x"],
        y=WEBHOOK_KEY["y"],
        expired_at=None,
    )
    name, request, kwargs = api.calls[0]
    assert name == "webhook_verification_key_get"
    assert (request.client_id, request.secret) == (CLIENT_ID, SECRET)
    assert request.key_id == WEBHOOK_KEY["kid"]
    assert kwargs["_request_timeout"] == client.TIMEOUT_SECONDS
    assert api.environments == ["sandbox"]


def test_webhook_key_keeps_a_retired_keys_expiry(api):
    data = {"key": WEBHOOK_KEY | {"expired_at": 1700000000}, "request_id": "r"}
    api.result = plaid_response(WebhookVerificationKeyGetResponse, data)
    key = client.get_webhook_verification_key(sandbox_credentials(), WEBHOOK_KEY["kid"])
    assert key.expired_at == 1700000000


def test_webhook_key_unknown_kid(api):
    api.result = plaid_error(400, "INVALID_INPUT", "INVALID_WEBHOOK_VERIFICATION_KEY_ID")
    with pytest.raises(client.PlaidError) as raised:
        client.get_webhook_verification_key(sandbox_credentials(), "nope")
    assert raised.value.code == "INVALID_WEBHOOK_VERIFICATION_KEY_ID"


def item_get_answer(status):
    return {
        "item": {"item_id": "item-1", "institution_id": "ins_43", "products": ["transactions"]},
        "status": status,
        "request_id": "req-1",
    }


def test_get_update_status_reads_plaids_last_updates(api):
    api.result = RawAnswer(
        item_get_answer(
            {
                "transactions": {
                    "last_successful_update": "2026-11-02T08:15:00Z",
                    "last_failed_update": "2026-12-01T09:30:00.123Z",
                },
                "investments": {"last_successful_update": "2026-12-01T10:00:00Z"},
                "last_webhook": None,
            }
        )
    )
    status = client.get_update_status(sandbox_credentials(), "access-sandbox-1")
    assert status == client.UpdateStatus(
        transactions_succeeded_at=datetime(2026, 11, 2, 8, 15, tzinfo=UTC),
        transactions_failed_at=datetime(2026, 12, 1, 9, 30, 0, 123000, tzinfo=UTC),
        investments_succeeded_at=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        investments_failed_at=None,
    )
    name, request, kwargs = api.calls[0]
    assert name == "item_get"
    assert request.client_id == CLIENT_ID and request.secret == SECRET
    assert request.access_token == "access-sandbox-1"
    assert kwargs["_request_timeout"] == client.TIMEOUT_SECONDS


@pytest.mark.parametrize("status", [None, {}, {"transactions": None, "investments": None}])
def test_get_update_status_before_plaid_has_said(api, status):
    api.result = RawAnswer(item_get_answer(status))
    assert client.get_update_status(sandbox_credentials(), "access-1") == client.UpdateStatus()


def institution_answer(status):
    return {
        "institution": {
            "institution_id": "ins_43",
            "name": "Bank",
            "products": ["transactions"],
            "country_codes": ["CA"],
            "status": status,
        },
        "request_id": "req-1",
    }


def test_get_institution_status_reads_transaction_updates(api):
    api.result = RawAnswer(
        institution_answer(
            {
                "item_logins": {"status": "HEALTHY", "breakdown": {"success": 0.99}},
                "transactions_updates": {
                    "status": "DEGRADED",
                    "last_status_change": "2026-12-01T09:30:00Z",
                    "breakdown": {
                        "success": 0.4237,
                        "error_plaid": 0.5,
                        "error_institution": 0.0763,
                        "refresh_interval": "DELAYED",
                    },
                },
            }
        )
    )
    status = client.get_institution_status(sandbox_credentials(), "ins_43")
    assert status == client.InstitutionStatus(
        success=Decimal("0.424"), status="DEGRADED", refresh_interval="DELAYED"
    )
    name, request, kwargs = api.calls[0]
    assert name == "institutions_get_by_id"
    assert request.client_id == CLIENT_ID and request.secret == SECRET
    assert request.institution_id == "ins_43"
    assert request.options.include_status is True
    assert [str(code) for code in request.country_codes] == client.COUNTRY_CODES
    assert kwargs["_request_timeout"] == client.TIMEOUT_SECONDS


@pytest.mark.parametrize(
    "status", [None, {}, {"item_logins": None}, {"transactions_updates": {"breakdown": {}}}]
)
def test_get_institution_status_when_plaid_reports_none(api, status):
    api.result = RawAnswer(institution_answer(status))
    assert client.get_institution_status(sandbox_credentials(), "ins_1") == (
        client.InstitutionStatus()
    )


def test_get_institution_status_whole_rate(api):
    api.result = RawAnswer(
        institution_answer({"transactions_updates": {"breakdown": {"success": 1}}})
    )
    assert client.get_institution_status(sandbox_credentials(), "ins_1").success == Decimal("1")
