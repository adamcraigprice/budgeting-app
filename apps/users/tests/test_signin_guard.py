"""Sign-in lockout and the repeat-press guard: a pending account's right password never counts
toward django-axes's lockout, approval clears any lockout on the address, a repeated press of
Sign in within the window is refused unchecked (so it never counts), and the sign-in page says
how many tries are left before the pause."""

import pytest
from allauth.account.models import EmailAddress
from allauth.core.context import request_context
from allauth.mfa.totp.internal.auth import TOTP
from axes.models import AccessAttempt
from django.core.cache import cache
from django.test import Client, RequestFactory

from apps.users import services
from apps.users.login import TOO_FAST
from apps.users.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "a-long-test-passphrase-42"
EMAIL = "waiting@example.com"


@pytest.fixture(autouse=True)
def _fresh_cache():
    cache.clear()
    yield
    cache.clear()


def pending_user(verified=True):
    user = User.objects.create_user(EMAIL, PASSWORD, approval="pending", is_active=False)
    EmailAddress.objects.create(user=user, email=EMAIL, verified=verified, primary=True)
    return user


def login(client, email=EMAIL, password=PASSWORD):
    return client.post("/accounts/login/", {"login": email, "password": password})


def failures(email=EMAIL):
    return sum(
        AccessAttempt.objects.filter(username=email).values_list("failures_since_start", flat=True)
    )


# Pending accounts aren't locked out by checking on their account.


def test_a_pending_accounts_right_password_never_counts(client):
    pending_user()
    for _ in range(8):
        response = login(client)
        assert response.status_code == 302 and response.url == "/signup/pending/"
    assert failures() == 0
    assert "_auth_user_id" not in client.session


def test_a_pending_unconfirmed_account_is_sent_to_confirm_not_counted(client):
    pending_user(verified=False)
    for _ in range(6):
        assert login(client).url == "/accounts/confirm-email/"
        cache.clear()  # allauth's 3-minute cooldown between confirmation emails
    assert failures() == 0


def test_a_pending_accounts_wrong_password_still_counts(client):
    # Otherwise anyone could guess a waiting account's password before it's approved.
    pending_user()
    for _ in range(4):
        assert login(client, password="wrong-password").status_code == 200
    assert login(client, password="wrong-password").status_code == 429


def test_sessions_still_load_only_active_accounts(client):
    user = pending_user()
    client.force_login(user, backend="apps.users.backends.ApprovalAuthenticationBackend")
    assert client.get("/").status_code == 302


def test_approval_clears_the_lockout(client):
    user = User.objects.create_superuser("boss@example.com", PASSWORD)
    waiting = pending_user()
    for _ in range(5):
        login(client, password="wrong-password")
    assert login(client).status_code == 429  # locked, right password or not
    request = RequestFactory().post("/")
    with request_context(request):
        services.approve_signup(request, waiting.pk, admin_id=user.pk)
    assert failures() == 0
    response = login(client)
    assert response.status_code == 302 and response.url == "/"
    assert client.get("/").status_code == 200


# The repeat-press guard.


@pytest.fixture
def guard_on(settings):
    settings.SIGNIN_REPEAT_WINDOW_SECONDS = 3


@pytest.fixture
def alice_user():
    user = User.objects.create_user("alice@example.com", PASSWORD)
    EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
    return user


def test_a_repeated_press_is_refused_unchecked_and_not_counted(client, guard_on, alice_user):
    assert login(client, "alice@example.com", "wrong-password").status_code == 200
    assert failures("alice@example.com") == 1
    for _ in range(10):
        response = login(client, "alice@example.com", "wrong-password")
        assert response.status_code == 302 and response.url == "/accounts/login/"
    assert failures("alice@example.com") == 1
    page = client.get("/accounts/login/")
    assert TOO_FAST in page.content.decode()


def test_a_repeated_press_never_checks_the_password(client, guard_on, alice_user):
    login(client, "alice@example.com", "wrong-password")
    response = login(client, "alice@example.com")  # right password, but too soon
    assert response.url == "/accounts/login/"
    assert "_auth_user_id" not in client.session


def test_the_guard_applies_to_addresses_with_no_account(client, guard_on):
    assert login(client, "nobody@example.com", "x-password-1").status_code == 200
    assert login(client, "nobody@example.com", "x-password-2").url == "/accounts/login/"
    assert failures("nobody@example.com") == 1


def test_after_the_window_a_press_counts_again(client, guard_on, alice_user):
    login(client, "alice@example.com", "wrong-password")
    cache.clear()  # the window passing
    assert login(client, "alice@example.com", "wrong-password").status_code == 200
    assert failures("alice@example.com") == 2


def test_the_guard_is_per_email(client, guard_on, alice_user):
    login(client, "alice@example.com", "wrong-password")
    assert login(client, "other@example.com", "wrong-password").status_code == 200


def test_the_guard_keeps_no_address_in_the_cache(guard_on, client, alice_user):
    from django.core.cache.backends.locmem import _caches

    login(client, "alice@example.com", "wrong-password")
    stored = " ".join(str(k) for c in _caches.values() for k in c)
    assert "alice@example.com" not in stored


# Warnings before the pause.


def test_the_page_warns_when_two_tries_are_left(client, alice_user):
    for _ in range(2):
        response = login(client, "alice@example.com", "wrong-password")
        assert "before sign-in for this email is paused" not in response.content.decode()
    response = login(client, "alice@example.com", "wrong-password")
    assert "2 tries left before sign-in for this email is paused for 15 minutes" in (
        response.content.decode()
    )
    response = login(client, "alice@example.com", "wrong-password")
    assert "1 try left" in response.content.decode()
    assert login(client, "alice@example.com", "wrong-password").status_code == 429


def test_the_lockout_page_says_what_happened_and_how_long(client, alice_user):
    for _ in range(5):
        response = login(client, "alice@example.com", "wrong-password")
    body = response.content.decode()
    assert response.status_code == 429
    assert "Sign-in is paused for 15 minutes" in body
    assert "5 failed sign-in attempts" in body


def test_the_waiting_page_says_signing_in_doesnt_count(client):
    assert "doesn't count against you" in client.get("/signup/pending/").content.decode()


def test_a_double_press_that_signed_in_says_nothing(client, guard_on, alice_user):
    # The first press signs in while the second, sent before its answer, is refused.
    second = Client()
    assert login(client, "alice@example.com").url == "/"
    assert login(second, "alice@example.com").url == "/accounts/login/"
    # The browser now holds the first press's session and the second's message.
    client.cookies["messages"] = second.cookies["messages"].value
    page = client.get("/accounts/login/", follow=True)
    assert page.redirect_chain[-1][0] == "/"
    assert TOO_FAST not in page.content.decode()


def test_a_double_press_that_reached_the_code_page_says_nothing(client, guard_on, alice_user):
    TOTP.activate(alice_user, "JBSWY3DPEHPK3PXP")
    second = Client()
    assert login(client, "alice@example.com").url == "/accounts/2fa/authenticate/"
    assert login(second, "alice@example.com").url == "/accounts/login/"
    client.cookies["messages"] = second.cookies["messages"].value
    page = client.get("/accounts/login/", follow=True)
    assert page.redirect_chain[-1][0] == "/accounts/2fa/authenticate/"
    assert TOO_FAST not in page.content.decode()


def test_signing_in_again_while_signed_in_isnt_refused(client, guard_on, alice_user):
    login(client, "alice@example.com")
    assert login(client, "alice@example.com").url == "/"


def test_approval_clears_a_lockout_kept_under_the_lowercase_address(client):
    admin = User.objects.create_superuser("boss@example.com", PASSWORD)
    waiting = pending_user()
    User.objects.filter(pk=waiting.pk).update(email="Waiting@Example.com")
    for _ in range(5):
        login(client, password="wrong-password")
    assert failures() == 5
    request = RequestFactory().post("/")
    with request_context(request):
        services.approve_signup(request, waiting.pk, admin_id=admin.pk)
    assert failures() == 0
