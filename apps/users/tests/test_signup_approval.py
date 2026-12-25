"""Open sign-up with approval: a sign-up without an invite is pending and inactive, gets its
confirmation email, and lands on the waiting page (never in the app) until it's approved."""

import re

import pytest
from allauth.account.models import EmailAddress
from django.contrib import admin
from django.contrib.auth.hashers import make_password
from django.core import mail
from django.core.cache import cache
from django.test import Client

from apps.users.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "a-long-test-passphrase-42"
EMAIL = "stranger@example.com"


def signup(client, email=EMAIL):
    return client.post(
        "/accounts/signup/", {"email": email, "password1": PASSWORD, "password2": PASSWORD}
    )


def login(client, email=EMAIL):
    return client.post("/accounts/login/", {"login": email, "password": PASSWORD})


def confirm_link():
    return re.search(r"https?://[^\s\"<]+/accounts/confirm-email/[^\s\"<]+/", mail.outbox[-1].body)


def test_signup_sends_a_confirmation_and_signs_nobody_in(client):
    response = signup(client)
    assert response.status_code == 302
    user = User.objects.get()
    assert user.approval == "pending" and not user.is_active
    assert len(mail.outbox) == 1
    assert "_auth_user_id" not in client.session
    assert client.get("/").status_code == 302


def test_a_taken_address_gets_the_same_answer_and_the_same_hashing(client, monkeypatch):
    """The hashing is most of what a sign-up costs: skipped for a taken address, how soon the
    page answers would tell a stranger who has an account."""
    hashed = []

    def counting(password, *args, **kwargs):
        hashed.append(password)
        return make_password(password, *args, **kwargs)

    monkeypatch.setattr("django.contrib.auth.base_user.make_password", counting)
    new = signup(client)
    assert hashed == [PASSWORD]
    before = User.objects.values().get()
    hashed.clear()
    cache.clear()  # allauth's cooldown between emails to one address
    taken = signup(Client(), email=EMAIL.upper())
    assert hashed == [PASSWORD]
    assert (taken.status_code, taken.url) == (new.status_code, new.url)
    assert User.objects.values().get() == before
    assert len(mail.outbox) == 2 and "already" in mail.outbox[1].body


def test_confirming_the_email_lands_on_the_waiting_page(client):
    signup(client)
    path = confirm_link().group(0).split("/", 3)[3]
    response = client.post("/" + path)
    assert response.status_code == 302
    assert response.url == "/signup/pending/"
    assert EmailAddress.objects.get().verified
    assert "_auth_user_id" not in client.session
    page = client.get("/signup/pending/")
    assert page.status_code == 200
    assert b"Waiting for approval" in page.content
    assert client.get("/").status_code == 302


def test_signing_in_before_confirmation_resends_the_confirmation(client):
    signup(client)
    mail.outbox.clear()
    client.logout()
    cache.clear()  # allauth's cooldown between confirmation emails (180 s) is on the cache
    response = login(client)
    assert response.status_code == 302 and response.url == "/accounts/confirm-email/"
    assert "_auth_user_id" not in client.session
    assert len(mail.outbox) == 1
    assert "confirm-email" in mail.outbox[0].body


def test_signing_in_while_pending_shows_the_waiting_page(client):
    signup(client)
    EmailAddress.objects.update(verified=True)
    client.logout()
    response = login(client)
    assert response.status_code == 302 and response.url == "/signup/pending/"
    assert "_auth_user_id" not in client.session
    assert client.get("/").status_code == 302


def test_a_pending_user_reaches_no_app_page_or_api(client):
    signup(client)
    user = User.objects.get()
    # Even a session that somehow names the user: inactive users are never request.user.
    client.force_login(user, backend="apps.users.backends.ApprovalAuthenticationBackend")
    for path in ["/", "/settings/", "/banking/", "/transactions/", "/ai/", "/admin/"]:
        response = client.get(path)
        assert response.status_code in (302, 403, 404), path
        if response.status_code == 302:
            assert "/accounts/login/" in response.url or "/admin/login/" in response.url, path


def test_once_approved_the_user_signs_in(client):
    signup(client)
    EmailAddress.objects.update(verified=True)
    User.objects.update(approval="approved", is_active=True)
    client.logout()
    response = login(client)
    assert response.status_code == 302 and response.url == "/"
    assert client.get("/").status_code == 200


def test_the_waiting_page_is_public_and_names_no_one(client):
    signup(client)
    client.get("/signup/pending/")  # shows (and uses up) allauth's "confirmation sent" message
    response = client.get("/signup/pending/")
    assert response.status_code == 200
    assert EMAIL.encode() not in response.content
    assert response.context.get("user") is None or not response.context["user"].is_authenticated


def test_signup_page_explains_approval(client):
    response = client.get("/accounts/signup/")
    assert b"approved by hand" in response.content


def test_existing_and_created_users_are_approved():
    user = User.objects.create_user("plain@example.com", PASSWORD)
    admin_user = User.objects.create_superuser("root@example.com", PASSWORD)
    assert user.approval == admin_user.approval == "approved"
    assert user.is_active and admin_user.is_active


def test_user_admin_shows_approval_read_only():
    user_admin = admin.site._registry[User]
    assert "approval" in user_admin.list_display
    assert "approval" in user_admin.list_filter
    assert {"approval", "approval_decided_at", "approval_decided_by"} <= set(
        user_admin.readonly_fields
    )


def test_a_pending_account_ticked_active_still_gets_no_session(client):
    # The review found this: "active" ticked by hand, then the email confirmed.
    signup(client)
    User.objects.update(is_active=True)
    client.logout()
    cache.clear()
    login(client)
    path = confirm_link().group(0).split("/", 3)[3]
    response = client.post("/" + path)
    assert response.status_code == 302 and response.url == "/signup/pending/"
    assert "_auth_user_id" not in client.session
    assert client.get("/").status_code == 302
    EmailAddress.objects.update(verified=True)
    assert login(client).url == "/signup/pending/"
    assert "_auth_user_id" not in client.session


def test_active_is_read_only_in_the_admin_while_pending(rf):
    user_admin = admin.site._registry[User]
    request = rf.get("/")
    pending = User.objects.create_user(EMAIL, PASSWORD, approval="pending", is_active=False)
    approved = User.objects.create_user("ok@example.com", PASSWORD)
    assert "is_active" in user_admin.get_readonly_fields(request, pending)
    assert "is_active" not in user_admin.get_readonly_fields(request, approved)
