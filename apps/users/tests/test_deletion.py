"""Deleting an account: re-auth (password, plus a code when 2FA is on), Plaid items revoked
first, keys and every row gone, and only an anonymous record left."""

import pytest
from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from allauth.mfa.recovery_codes.internal.auth import RecoveryCodes
from allauth.mfa.totp.internal.auth import TOTP, format_hotp_value, hotp_value
from axes.models import AccessAttempt, AccessLog
from django.apps import apps
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.ai.models import LLMCredential
from apps.banking.models import Account
from apps.core.audit import Actor
from apps.core.models import AuditEvent, OwnedModel
from apps.plaid_sync import client as plaid_client
from apps.plaid_sync.models import PlaidCredentials, PlaidItem, Status
from apps.plaid_sync.tests.conftest import make_credentials, make_item
from apps.transactions.models import Transaction
from apps.users import deletion
from apps.users.models import AccountDeletion, Invite, User

pytestmark = pytest.mark.django_db

PASSWORD = "x-password-123"
TOTP_SECRET = "JBSWY3DPEHPK3PXP"
URL = "/settings/data/delete/"


@pytest.fixture
def removed(monkeypatch):
    """Plaid answers every revoke; the list holds the access tokens it was asked to remove."""
    calls = []
    monkeypatch.setattr(plaid_client, "remove_item", lambda credentials, token: calls.append(token))
    monkeypatch.setattr(plaid_client, "validate", lambda *args: Status.CONNECTED)
    return calls


def seed(user):
    EmailAddress.objects.create(user=user, email=user.email, verified=True, primary=True)
    account = Account.objects.create(user=user, name="Chequing", type="chequing")
    Transaction.objects.create(
        user=user,
        account=account,
        date="2026-10-01",
        amount="-12.50",
        merchant_name="Pizza Nova",
        kind="expense",
    )
    LLMCredential.objects.create(
        user=user, provider="groq", api_key="gsk_test_key_000001", validated_at=timezone.now()
    )
    credentials = make_credentials(user)
    make_item(credentials, 1)
    make_item(credentials, 2)
    return credentials


def owned_rows(user_id):
    return sum(
        model.objects.filter(user_id=user_id).count()
        for model in apps.get_models()
        if issubclass(model, OwnedModel)
    )


def current_totp(secret=TOTP_SECRET):
    counter = int(timezone.now().timestamp()) // 30
    return format_hotp_value(hotp_value(secret, counter))


def test_delete_revokes_plaid_then_removes_everything_and_leaves_an_anonymous_record(
    alice, bob, removed
):
    seed(alice)
    seed(bob)
    AccessAttempt.objects.create(
        username="alice@example.com", ip_address="203.0.113.9", failures_since_start=1
    )
    AccessLog.objects.create(username="Alice@Example.com", ip_address="203.0.113.9")
    AccessLog.objects.create(username="bob@example.com", ip_address="203.0.113.9")
    invite = Invite.objects.create(used_by=alice, expires_at=timezone.now(), used_at=timezone.now())
    alice_id, bob_rows = alice.pk, owned_rows(bob.pk)

    record = deletion.delete_account(Actor.for_user(alice))

    assert removed == ["access-sandbox-token-1", "access-sandbox-token-2"]
    assert not User.objects.filter(pk=alice_id).exists()
    assert owned_rows(alice_id) == 0
    assert not EmailAddress.objects.filter(email="alice@example.com").exists()
    assert not AccessAttempt.objects.exists()
    assert list(AccessLog.objects.values_list("username", flat=True)) == ["bob@example.com"]
    invite.refresh_from_db()
    assert invite.used_by is None
    # Bob is untouched.
    assert owned_rows(bob.pk) == bob_rows and PlaidItem.objects.filter(user=bob).count() == 2
    assert LLMCredential.objects.filter(user=bob).exists()
    # The record says how much, never who.
    assert AccountDeletion.objects.get() == record
    assert record.plaid_items == 2 and record.rows_deleted > 30
    names = {f.name for f in AccountDeletion._meta.get_fields()}
    assert names == {"id", "deleted_at", "rows_deleted", "plaid_items"}


def test_delete_stops_with_the_account_intact_when_plaid_is_unreachable(alice, monkeypatch):
    seed(alice)

    def remove(credentials, token):
        if token.endswith("-2"):
            raise plaid_client.Unreachable

    monkeypatch.setattr(plaid_client, "remove_item", remove)

    with pytest.raises(ValidationError, match="Couldn't reach Plaid"):
        deletion.delete_account(Actor.for_user(alice))

    assert User.objects.filter(pk=alice.pk).exists()
    assert Transaction.objects.filter(user=alice).count() == 1
    assert PlaidCredentials.objects.filter(user=alice).exists()
    assert LLMCredential.objects.filter(user=alice).exists()
    # The item Plaid did revoke stays gone, so the retry resumes with the other.
    assert PlaidItem.objects.filter(user=alice).count() == 1
    assert not AccountDeletion.objects.exists()

    monkeypatch.setattr(plaid_client, "remove_item", lambda credentials, token: None)
    record = deletion.delete_account(Actor.for_user(alice))
    assert record.plaid_items == 1 and not User.objects.filter(pk=alice.pk).exists()


def test_delete_goes_ahead_when_plaid_refuses_a_revoke(alice, monkeypatch):
    seed(alice)

    def remove(credentials, token):
        raise plaid_client.PlaidError("ITEM_ERROR", "ITEM_NOT_FOUND")

    monkeypatch.setattr(plaid_client, "remove_item", remove)
    deletion.delete_account(Actor.for_user(alice))
    assert not User.objects.filter(pk=alice.pk).exists()


def test_only_the_user_deletes_their_own_account(alice):
    with pytest.raises(PermissionDenied):
        deletion.delete_account(Actor.system())
    assert User.objects.filter(pk=alice.pk).exists()


def test_page_deletes_with_the_password_and_signs_out_everywhere(client, alice, bob, removed):
    seed(alice)
    seed(bob)
    client.force_login(alice)
    other_device = type(client)()
    other_device.force_login(alice)
    bobs = type(client)()
    bobs.force_login(bob)

    page = client.get(URL).content.decode()
    assert "2 linked institutions" in page and "alice@example.com" in page
    assert 'name="code"' not in page

    response = client.post(URL, {"password": PASSWORD}, follow=True)

    assert response.redirect_chain[0] == (reverse("account_login"), 302)
    assert "Your account and all of your data were deleted." in response.content.decode()
    assert not User.objects.filter(email="alice@example.com").exists()
    assert len(removed) == 2
    assert client.get("/").status_code == 302
    assert other_device.get("/").status_code == 302
    assert bobs.get("/").status_code == 200
    assert Session.objects.count() <= 2  # bob's, and the fresh one holding the message
    assert AccountDeletion.objects.count() == 1


def test_wrong_password_deletes_nothing(client, alice, removed):
    seed(alice)
    client.force_login(alice)
    response = client.post(URL, {"password": "not-my-password"})
    assert response.status_code == 200
    assert "That isn&#x27;t your password." in response.content.decode()
    assert client.post(URL, {}).status_code == 200
    assert User.objects.filter(pk=alice.pk).exists() and removed == []
    assert PlaidItem.objects.filter(user=alice).count() == 2


def test_password_tries_are_limited(client, alice, removed):
    seed(alice)
    client.force_login(alice)
    for _ in range(5):
        client.post(URL, {"password": "not-my-password"})
    response = client.post(URL, {"password": PASSWORD})
    assert "Too many tries" in response.content.decode()
    assert User.objects.filter(pk=alice.pk).exists() and removed == []


def test_2fa_users_need_a_code_too(client, alice, removed):
    seed(alice)
    TOTP.activate(alice, TOTP_SECRET)
    client.force_login(alice)
    assert 'name="code"' in client.get(URL).content.decode()

    assert client.post(URL, {"password": PASSWORD}).status_code == 200
    response = client.post(URL, {"password": PASSWORD, "code": "000000"})
    assert "That code isn&#x27;t right" in response.content.decode()
    assert User.objects.filter(pk=alice.pk).exists() and removed == []

    response = client.post(URL, {"password": PASSWORD, "code": current_totp()})
    assert response.status_code == 302
    assert not User.objects.filter(pk=alice.pk).exists()
    assert not Authenticator.objects.exists()


def test_a_wrong_password_never_spends_a_recovery_code(client, alice, removed):
    seed(alice)
    TOTP.activate(alice, TOTP_SECRET)
    codes = RecoveryCodes.activate(alice)
    code = codes.get_unused_codes()[0]
    client.force_login(alice)
    client.post(URL, {"password": "not-my-password", "code": code})
    fresh = RecoveryCodes(Authenticator.objects.get(user=alice, type="recovery_codes"))
    assert code in fresh.get_unused_codes()
    assert client.post(URL, {"password": PASSWORD, "code": code}).status_code == 302
    assert not User.objects.filter(pk=alice.pk).exists()


def test_page_keeps_the_account_when_plaid_is_unreachable(client, alice, monkeypatch):
    seed(alice)

    def remove(credentials, token):
        raise plaid_client.Unreachable

    monkeypatch.setattr(plaid_client, "remove_item", remove)
    client.force_login(alice)
    response = client.post(URL, {"password": PASSWORD})
    assert response.status_code == 200
    assert "reach Plaid" in response.content.decode()
    assert User.objects.filter(pk=alice.pk).exists()
    assert client.get("/").status_code == 200  # still signed in


def test_delete_page_needs_a_sign_in(client, alice):
    response = client.post(URL, {"password": PASSWORD})
    assert response.status_code == 302 and "/accounts/login/" in response.url
    assert User.objects.filter(pk=alice.pk).exists()


def test_deleting_one_user_leaves_the_others_audit_log(alice, bob, removed):
    seed(alice)
    before = AuditEvent.objects.filter(user=bob).count()
    assert before and AuditEvent.objects.filter(user=alice).exists()
    deletion.delete_account(Actor.for_user(alice))
    assert AuditEvent.objects.filter(user=bob).count() == before
    assert not AuditEvent.objects.exclude(user=bob).exists()


def unreachable(*args):
    raise plaid_client.Unreachable


def test_2fa_code_is_kept_when_plaid_is_unreachable_before_the_delete(client, alice, monkeypatch):
    seed(alice)
    TOTP.activate(alice, TOTP_SECRET)
    code = RecoveryCodes.activate(alice).get_unused_codes()[0]
    monkeypatch.setattr(plaid_client, "validate", unreachable)
    monkeypatch.setattr(plaid_client, "remove_item", unreachable)
    client.force_login(alice)

    response = client.post(URL, {"password": PASSWORD, "code": code})

    assert response.status_code == 200 and "reach Plaid" in response.content.decode()
    assert "used up" not in response.content.decode()
    fresh = RecoveryCodes(Authenticator.objects.get(user=alice, type="recovery_codes"))
    assert code in fresh.get_unused_codes()
    assert User.objects.filter(pk=alice.pk).exists()
    assert PlaidItem.objects.filter(user=alice).count() == 2


def test_the_plaid_check_needs_the_password_first(client, alice, monkeypatch):
    seed(alice)
    TOTP.activate(alice, TOTP_SECRET)
    checked = []
    monkeypatch.setattr(plaid_client, "validate", lambda *args: checked.append(args))
    client.force_login(alice)
    client.post(URL, {"password": "not-my-password", "code": "000000"})
    assert checked == []


def test_page_says_the_code_was_spent_when_plaid_drops_mid_delete(client, alice, monkeypatch):
    seed(alice)
    TOTP.activate(alice, TOTP_SECRET)
    monkeypatch.setattr(plaid_client, "validate", lambda *args: Status.CONNECTED)
    monkeypatch.setattr(plaid_client, "remove_item", unreachable)
    client.force_login(alice)

    response = client.post(URL, {"password": PASSWORD, "code": current_totp()})

    page = response.content.decode()
    assert response.status_code == 200 and "reach Plaid" in page and "use a fresh one" in page
    assert User.objects.filter(pk=alice.pk).exists()


def test_no_plaid_check_without_linked_items(alice, monkeypatch):
    make_credentials(alice)
    monkeypatch.setattr(plaid_client, "validate", unreachable)
    deletion.check_plaid_reachable(alice)  # keys with no items: nothing to revoke, no call


def test_admin_history_about_the_user_goes_but_other_entries_stay(alice, bob, removed):
    from django.contrib.admin.models import CHANGE, LogEntry
    from django.contrib.contenttypes.models import ContentType

    staff = User.objects.create_user("staff@example.com", PASSWORD, is_staff=True)
    user_type = ContentType.objects.get_for_model(User)
    for target in (alice, bob):
        LogEntry.objects.create(
            user=staff,
            content_type=user_type,
            object_id=str(target.pk),
            object_repr=target.email,
            action_flag=CHANGE,
        )
    alice_id = str(alice.pk)

    deletion.delete_account(Actor.for_user(alice))

    assert not LogEntry.objects.filter(object_id=alice_id).exists()
    assert not LogEntry.objects.filter(object_repr="alice@example.com").exists()
    assert LogEntry.objects.filter(object_id=str(bob.pk), user=staff).exists()
