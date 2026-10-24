import json

import plaid
import pytest
import urllib3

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
