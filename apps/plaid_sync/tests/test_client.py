import json
from datetime import UTC, datetime

import plaid
import pytest
import urllib3
from plaid.model.accounts_get_response import AccountsGetResponse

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

    def accounts_get(self, request, **kwargs):
        return self._answer("accounts_get", request, **kwargs)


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


def test_get_accounts_reads_plaids_answer(api):
    api.result = plaid_response(AccountsGetResponse, ACCOUNTS_ANSWER)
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
        ),
        client.PlaidAccount(
            account_id="acc-2",
            name="Crypto",
            official_name="",
            mask="",
            type="investment",
            subtype="",
            currency="",
        ),
    ]
    name, request, _ = api.calls[0]
    assert name == "accounts_get"
    assert request.access_token == "access-sandbox-1"
