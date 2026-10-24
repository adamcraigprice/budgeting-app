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
