import pytest
from django.core.cache import cache

from apps.users.models import User


@pytest.fixture(autouse=True)
def _clear_cache():
    # allauth's rate limits and used-TOTP-code markers live in the cache; don't leak between tests.
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def alice(db):
    return User.objects.create_user("alice@example.com", "x-password-123")


@pytest.fixture
def bob(db):
    return User.objects.create_user("bob@example.com", "x-password-123")


@pytest.fixture(autouse=True)
def _no_plaid_network(monkeypatch):
    """No test reaches Plaid. Tests that need answers fake `client.validate`/`remove_item`
    (apps/plaid_sync/tests/conftest.py) or `client._api` itself (test_client.py)."""

    def refuse(environment):
        raise AssertionError("A test tried to reach Plaid.")

    monkeypatch.setattr("apps.plaid_sync.client._api", refuse)


@pytest.fixture(autouse=True)
def _no_valet_network(monkeypatch):
    """No test reaches the Bank of Canada. Tests store rates (`core.fx.store_rates`) or fake
    `fx._get` themselves (apps/core/tests/test_fx.py)."""

    def refuse(url):
        raise AssertionError("A test tried to reach the Bank of Canada.")

    monkeypatch.setattr("apps.core.fx._get", refuse)


@pytest.fixture
def valet_down(monkeypatch):
    """The Bank of Canada doesn't answer: pages fall back to stored rates."""
    from apps.core import fx

    def unreachable(url):
        raise fx.RatesUnavailable

    monkeypatch.setattr("apps.core.fx._get", unreachable)


@pytest.fixture
def usd_rates(db):
    """Stores {date: rate} (strings are fine) as Bank of Canada USD to CAD rates."""
    from decimal import Decimal

    from apps.core import fx

    def store(rates):
        fx.store_rates({day: Decimal(rate) for day, rate in rates.items()})

    return store


@pytest.fixture(autouse=True)
def _no_llm_network(monkeypatch):
    """No test reaches an LLM provider. Key-check tests fake `ai.keycheck._get` themselves
    (apps/ai/tests/conftest.py has `fake_keycheck`)."""

    def refuse(url, headers):
        raise AssertionError("A test tried to reach an LLM provider.")

    monkeypatch.setattr("apps.ai.keycheck._get", refuse)


@pytest.fixture(autouse=True)
def _no_llm_calls(monkeypatch):
    """No test reaches an LLM through the gateway either: building any provider client fails.
    Gateway tests fake `providers.adapter_for` (apps/ai/tests/conftest.py has `fake_llm`), and
    adapter tests hand the SDKs a mock transport (apps/ai/tests/test_providers.py)."""

    def refuse():
        raise AssertionError("A test tried to reach an LLM provider.")

    monkeypatch.setattr("apps.ai.providers._http_client", refuse)
