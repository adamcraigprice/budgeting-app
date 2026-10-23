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
