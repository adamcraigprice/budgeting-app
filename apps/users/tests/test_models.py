import uuid

import pytest
from django.contrib.auth import authenticate, get_user_model
from django.db import IntegrityError
from django.test import RequestFactory

User = get_user_model()

pytestmark = pytest.mark.django_db


def test_custom_user_model_is_active():
    assert User._meta.label == "users.User"


def test_user_has_uuid_primary_key_and_no_username():
    user = User.objects.create_user(email="me@example.com", password="pw-123-long-enough")
    assert isinstance(user.pk, uuid.UUID)
    assert User.USERNAME_FIELD == "email"
    assert not hasattr(user, "username")
    assert not user.is_staff
    assert not user.is_superuser


def test_email_is_lowercased_and_trimmed():
    user = User.objects.create_user(email="  Alice@Example.COM ", password="pw-123-long-enough")
    assert user.email == "alice@example.com"


def test_email_is_unique_regardless_of_case():
    User.objects.create_user(email="alice@example.com", password="pw-123-long-enough")
    with pytest.raises(IntegrityError):
        User.objects.create_user(email="ALICE@example.com", password="pw-123-long-enough")


def test_saving_a_user_lowercases_email():
    user = User.objects.create_user(email="bob@example.com", password="pw-123-long-enough")
    user.email = "Bob@Example.com"
    user.save()
    user.refresh_from_db()
    assert user.email == "bob@example.com"


def test_email_is_required():
    with pytest.raises(ValueError):
        User.objects.create_user(email="", password="pw-123-long-enough")


def test_password_is_hashed_and_login_is_by_email():
    User.objects.create_user(email="carol@example.com", password="pw-123-long-enough")
    user = User.objects.get(email="carol@example.com")
    assert user.password != "pw-123-long-enough"
    # Axes needs the request to check lockouts, as allauth's login view passes it.
    request = RequestFactory().post("/accounts/login/")
    assert authenticate(request, email="carol@example.com", password="pw-123-long-enough") == user
    assert authenticate(request, email="carol@example.com", password="wrong") is None


def test_create_superuser_sets_flags():
    admin = User.objects.create_superuser(email="admin@example.com", password="pw-123-long-enough")
    assert admin.is_staff and admin.is_superuser


def test_create_superuser_rejects_non_staff():
    with pytest.raises(ValueError):
        User.objects.create_superuser(
            email="admin@example.com", password="pw-123-long-enough", is_staff=False
        )
