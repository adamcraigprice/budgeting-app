"""Sign-in: email login, TOTP 2FA with encrypted secrets, axes lockout, the 30-minute idle
timeout, login required by default, the CSP header, and an admin limited to users and invites."""

from datetime import timedelta

import pytest
from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from allauth.mfa.recovery_codes.internal.auth import RecoveryCodes
from allauth.mfa.totp.internal.auth import TOTP, format_hotp_value, hotp_value
from axes.models import AccessAttempt
from django.contrib import admin
from django.contrib.sessions.models import Session
from django.utils import timezone

from apps.core import crypto
from apps.users.models import Invite, User

pytestmark = pytest.mark.django_db

PASSWORD = "a-long-test-passphrase-42"


@pytest.fixture
def user():
    user = User.objects.create_user("alice@example.com", PASSWORD)
    EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
    return user


def login(client, email="alice@example.com", password=PASSWORD):
    return client.post("/accounts/login/", {"login": email, "password": password})


def current_totp(secret):
    counter = int(timezone.now().timestamp()) // 30
    return format_hotp_value(hotp_value(secret, counter))


def test_login_by_email_is_case_insensitive(client, user):
    response = login(client, email="ALICE@Example.com")
    assert response.status_code == 302 and response.url == "/"
    assert client.get("/").status_code == 200


def test_unverified_email_cannot_sign_in(client, user):
    EmailAddress.objects.filter(user=user).update(verified=False)
    login(client)
    assert client.get("/").status_code == 302


def test_totp_is_required_once_enabled(client, user):
    secret = "JBSWY3DPEHPK3PXP"
    TOTP.activate(user, secret)

    response = login(client)
    assert response.status_code == 302 and response.url == "/accounts/2fa/authenticate/"
    assert client.get("/").status_code == 302  # password alone isn't enough

    client.post("/accounts/2fa/authenticate/", {"code": "000000"})
    assert client.get("/").status_code == 302

    response = client.post("/accounts/2fa/authenticate/", {"code": current_totp(secret)})
    assert response.status_code == 302
    assert client.get("/").status_code == 200


def test_recovery_code_signs_in(client, user):
    TOTP.activate(user, "JBSWY3DPEHPK3PXP")
    codes = RecoveryCodes.activate(user).get_unused_codes()

    login(client)
    client.post("/accounts/2fa/authenticate/", {"code": codes[0]})
    assert client.get("/").status_code == 200


def test_mfa_secrets_are_encrypted_at_rest(user):
    secret = "JBSWY3DPEHPK3PXP"
    TOTP.activate(user, secret)
    RecoveryCodes.activate(user)

    for authenticator in Authenticator.objects.filter(user=user):
        stored = authenticator.data.get("secret") or authenticator.data.get("seed")
        assert stored and secret not in stored
        assert crypto.decrypt(stored)  # readable only with FIELD_ENCRYPTION_KEY
    totp = Authenticator.objects.get(user=user, type=Authenticator.Type.TOTP)
    assert crypto.decrypt(totp.data["secret"]) == secret


def test_axes_locks_out_after_five_failures(client, user):
    for _ in range(4):
        assert login(client, password="wrong-password").status_code == 200
    response = login(client, password="wrong-password")
    assert response.status_code == 429
    assert "Too many failed sign-in attempts" in response.content.decode()

    response = login(client)  # the right password, but locked out
    assert response.status_code == 429
    assert client.get("/").status_code == 302


def test_lockout_lifts_after_the_cooloff(client, user):
    for _ in range(5):
        login(client, password="wrong-password")
    AccessAttempt.objects.update(attempt_time=timezone.now() - timedelta(minutes=16))
    assert login(client).status_code == 302


def test_lockout_is_per_email_and_ip(client, user):
    for _ in range(5):
        login(client, password="wrong-password")

    # Same email from another address still works, so a stranger can't lock you out everywhere.
    response = client.post(
        "/accounts/login/",
        {"login": "alice@example.com", "password": PASSWORD},
        REMOTE_ADDR="203.0.113.9",
    )
    assert response.status_code == 302


def test_session_expires_after_30_idle_minutes(client, user):
    login(client)
    session = Session.objects.get()
    remaining = session.expire_date - timezone.now()
    assert timedelta(minutes=29) < remaining <= timedelta(minutes=30)

    # Any request pushes the expiry forward again.
    Session.objects.update(expire_date=timezone.now() + timedelta(minutes=5))
    assert client.get("/").status_code == 200
    assert Session.objects.get().expire_date - timezone.now() > timedelta(minutes=29)

    # Idle past the limit: the session is gone and the user must sign in again.
    Session.objects.update(expire_date=timezone.now() - timedelta(seconds=1))
    assert client.get("/").status_code == 302


def test_pages_require_login_by_default(client):
    response = client.get("/")
    assert response.status_code == 302
    assert response.url == "/accounts/login/?next=/"
    assert client.get("/accounts/login/").status_code == 200


def test_responses_carry_a_strict_csp(client):
    csp = client.get("/accounts/login/").headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp
    assert "object-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "unsafe-inline" not in csp and "unsafe-eval" not in csp


def test_admin_registers_only_users_and_invites():
    assert set(admin.site._registry) == {User, Invite}


def test_admin_login_goes_through_allauth(client):
    response = client.get("/admin/login/?next=/admin/")
    assert response.status_code == 302
    assert response.url.startswith("/accounts/login/")


def test_admin_rejects_signed_in_non_staff(client, user):
    login(client)
    assert client.get("/admin/").status_code in (302, 403)
    assert client.get("/admin/login/").status_code == 403


def test_staff_can_open_the_admin_after_a_2fa_code(client, user):
    # The full flow is in test_admin_mfa.py; here: staff get past the staff check to the 2FA gate.
    User.objects.filter(pk=user.pk).update(is_staff=True, is_superuser=True)
    secret = "JBSWY3DPEHPK3PXP"
    TOTP.activate(user, secret)
    assert login(client).url == "/"
    assert client.get("/admin/").url.startswith("/accounts/2fa/reauthenticate/")
    client.post("/accounts/2fa/reauthenticate/", {"code": current_totp(secret)})
    assert client.get("/admin/").status_code == 200
    assert client.get("/admin/users/invite/").status_code == 200
