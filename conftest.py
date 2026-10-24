import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def _clear_cache():
    # allauth's rate limits and used-TOTP-code markers live in the cache; don't leak between tests.
    cache.clear()
    yield
    cache.clear()
