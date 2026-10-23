import pytest

from apps.users.models import User


@pytest.fixture
def alice(db):
    return User.objects.create_user("alice@example.com", "x-password-123")


@pytest.fixture
def bob(db):
    return User.objects.create_user("bob@example.com", "x-password-123")
