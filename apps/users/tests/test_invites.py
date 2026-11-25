"""Invites: a link pre-approves one sign-up, once, before it expires. Sign-up without one is
open but waits for approval (test_signup_approval.py)."""

from datetime import timedelta
from io import StringIO

import pytest
from allauth.account.internal.flows.login import AUTHENTICATION_METHODS_SESSION_KEY
from allauth.mfa.totp.internal.auth import TOTP
from django.core import mail
from django.core.management import CommandError, call_command
from django.utils import timezone

from apps.users import services
from apps.users.models import Invite, User

pytestmark = pytest.mark.django_db

PASSWORD = "a-long-test-passphrase-42"


def signup(client, email="new@example.com"):
    return client.post(
        "/accounts/signup/", {"email": email, "password1": PASSWORD, "password2": PASSWORD}
    )


def test_signup_without_an_invite_is_saved_pending(client):
    response = client.get("/accounts/signup/")
    assert response.status_code == 200
    assert "account/signup.html" in [t.name for t in response.templates]

    signup(client)
    user = User.objects.get()
    assert user.approval == "pending" and not user.is_active


def test_valid_invite_opens_signup_once(client):
    invite, code = services.create_invite()

    # The link opens signup for this session and shows the privacy note first
    # (test_onboarding.py checks the note).
    response = client.get(f"/invite/{code}/")
    assert response.status_code == 200
    assert "users/invite_welcome.html" in [t.name for t in response.templates]
    assert client.get("/accounts/signup/").templates[0].name == "account/signup.html"

    response = signup(client, email="New.Person@Example.com")
    assert response.status_code == 302
    user = User.objects.get()
    assert user.email == "new.person@example.com"
    invite.refresh_from_db()
    assert invite.used_by == user and invite.used_at is not None
    assert user.approval == "approved" and user.is_active

    # Email verification is mandatory: a confirmation goes out, and the user isn't signed in yet.
    assert len(mail.outbox) == 1
    assert client.get("/").status_code == 302

    # A second sign-up from the same session isn't pre-approved, and the link no longer works.
    signup(client, email="second@example.com")
    second = User.objects.get(email="second@example.com")
    assert second.approval == "pending" and not second.is_active
    assert client.get(f"/invite/{code}/").status_code == 404


def test_unknown_invite_is_rejected(client):
    services.create_invite()
    response = client.get("/invite/not-a-real-code/")
    assert response.status_code == 404
    assert "invite_id" not in client.session


def test_expired_invite_is_rejected(client):
    invite, code = services.create_invite()
    Invite.objects.filter(pk=invite.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    assert client.get(f"/invite/{code}/").status_code == 404


def test_invite_expiring_after_the_link_was_opened_leaves_signup_pending(client):
    invite, code = services.create_invite()
    client.get(f"/invite/{code}/")
    Invite.objects.filter(pk=invite.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    signup(client)
    user = User.objects.get()
    assert user.approval == "pending" and not user.is_active
    invite.refresh_from_db()
    assert invite.used_by is None


def test_redeem_is_single_use():
    invite, _ = services.create_invite()
    first = User.objects.create_user("a@example.com", PASSWORD)
    second = User.objects.create_user("b@example.com", PASSWORD)
    assert services.redeem_invite(invite.pk, first) is True
    assert services.redeem_invite(invite.pk, second) is False
    invite.refresh_from_db()
    assert invite.used_by == first


def test_only_the_code_hash_is_stored():
    invite, code = services.create_invite()
    assert invite.code_hash == services.hash_code(code)
    stored = Invite.objects.filter(pk=invite.pk).values().get()
    assert code not in [str(v) for v in stored.values()]


def test_create_invite_command_prints_a_working_link(client, settings):
    settings.APP_BASE_URL = "https://budget.example.com/"
    out = StringIO()
    call_command("create_invite", "--days", "3", stdout=out)

    url = out.getvalue().strip().splitlines()[-1]
    assert url.startswith("https://budget.example.com/invite/")
    invite = Invite.objects.get()
    assert timedelta(days=2, hours=23) < invite.expires_at - timezone.now() <= timedelta(days=3)
    assert client.get(url.removeprefix("https://budget.example.com")).status_code == 200


def test_create_invite_command_rejects_non_positive_days():
    with pytest.raises(CommandError):
        call_command("create_invite", "--days", "0", stdout=StringIO())


def staff_login(client, superuser=True):
    user = User.objects.create_user("boss@example.com", PASSWORD)
    User.objects.filter(pk=user.pk).update(is_staff=True, is_superuser=superuser)
    client.force_login(user)
    # The admin's 2FA gate (test_admin_mfa.py): an authenticator and a code entered this session.
    totp = TOTP.activate(user, "JBSWY3DPEHPK3PXP")
    session = client.session
    session[AUTHENTICATION_METHODS_SESSION_KEY] = [
        {"method": "mfa", "at": 0, "id": totp.instance.pk, "type": "totp"}
    ]
    session.save()
    return user


def test_a_superuser_creates_an_invite_in_the_admin_and_sees_the_link_once(client, settings):
    settings.APP_BASE_URL = "https://copia.example.com"
    boss = staff_login(client)

    assert client.get("/admin/users/invite/add/").status_code == 200
    response = client.post("/admin/users/invite/add/", {"days": "3"})

    assert response.status_code == 200
    invite = Invite.objects.get()
    assert invite.created_by == boss
    assert invite.expires_at - invite.created_at < timedelta(days=3, minutes=1)
    link = response.context["link"]
    assert link.startswith("https://copia.example.com/invite/") and link.endswith("/")
    code = link.removeprefix("https://copia.example.com/invite/").removesuffix("/")
    assert services.find_usable_invite(code) == invite
    assert "no-cache" in response["Cache-Control"] or "no-store" in response["Cache-Control"]

    # The code isn't stored, so the list can't show it again.
    assert code not in client.get("/admin/users/invite/").content.decode()


@pytest.mark.parametrize("days", ["", "0", "31", "abc"])
def test_the_admin_rejects_a_bad_expiry_without_creating_an_invite(client, days):
    staff_login(client)
    response = client.post("/admin/users/invite/add/", {"days": days})
    assert response.status_code == 200 and response.context["link"] is None
    assert not Invite.objects.exists()


def test_only_a_superuser_can_add_invites(client):
    staff_login(client, superuser=False)
    assert client.get("/admin/users/invite/add/").status_code == 403
    assert client.post("/admin/users/invite/add/", {"days": "3"}).status_code == 403
    assert not Invite.objects.exists()
