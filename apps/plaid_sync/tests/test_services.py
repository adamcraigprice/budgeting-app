import json

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.plaid_sync import client, services
from apps.plaid_sync.models import PlaidCredentials, PlaidItem, Status

from .conftest import (
    CLIENT_ID,
    NEW_CLIENT_ID,
    NEW_SECRET,
    SECRET,
    make_credentials,
    make_item,
)

pytestmark = pytest.mark.django_db


def audit_text(user):
    return json.dumps(list(AuditEvent.objects.filter(user=user).values("action", "changes")))


# connect


def test_connect_saves_keys_plaid_accepts(alice, fake_plaid):
    credentials = services.connect(Actor.for_user(alice), "sandbox", CLIENT_ID, SECRET)
    assert fake_plaid.validated == [("sandbox", CLIENT_ID, SECRET)]
    assert credentials.status == Status.CONNECTED
    assert credentials.validated_at is not None
    event = AuditEvent.objects.get(user=alice, object_type="plaid_sync.plaidcredentials")
    assert event.changes["secret"] == {"changed": True}
    assert event.changes["client_id"] == {"changed": True}
    assert SECRET not in audit_text(alice) and CLIENT_ID not in audit_text(alice)


def test_connect_saves_sandbox_only_production_keys(alice, fake_plaid):
    fake_plaid.status = Status.SANDBOX_ONLY
    credentials = services.connect(Actor.for_user(alice), "production", CLIENT_ID, SECRET)
    assert credentials.status == Status.SANDBOX_ONLY


def test_connect_never_saves_rejected_keys(alice, fake_plaid):
    fake_plaid.status = Status.INVALID
    with pytest.raises(ValidationError, match="Plaid rejected these keys.*Sandbox secret"):
        services.connect(Actor.for_user(alice), "sandbox", CLIENT_ID, SECRET)
    assert not PlaidCredentials.objects.exists()
    assert not AuditEvent.objects.filter(user=alice, object_type__startswith="plaid_sync").exists()


def test_connect_saves_nothing_when_plaid_is_unreachable(alice, fake_plaid):
    fake_plaid.status = client.Unreachable()
    with pytest.raises(ValidationError, match="Couldn't reach Plaid"):
        services.connect(Actor.for_user(alice), "sandbox", CLIENT_ID, SECRET)
    assert not PlaidCredentials.objects.exists()


def test_connect_refuses_a_second_set_for_the_same_environment(alice, fake_plaid):
    make_credentials(alice)
    with pytest.raises(ValidationError, match="Replace them instead"):
        services.connect(Actor.for_user(alice), "sandbox", NEW_CLIENT_ID, NEW_SECRET)
    assert fake_plaid.validated == []


def test_connect_for_another_user_is_denied(alice, bob, fake_plaid):
    with pytest.raises(PermissionDenied):
        services.connect(Actor.for_user(bob), "sandbox", CLIENT_ID, SECRET, user=alice)
    assert fake_plaid.validated == []


# replace_keys


def test_new_secret_for_the_same_client_id_keeps_items(alice, fake_plaid):
    credentials = make_credentials(alice)
    make_item(credentials)
    services.replace_keys(Actor.for_user(alice), credentials, CLIENT_ID, NEW_SECRET)
    fresh = PlaidCredentials.objects.get(pk=credentials.pk)
    assert fresh.secret == NEW_SECRET
    assert PlaidItem.objects.filter(credentials=credentials).count() == 1
    assert fake_plaid.removed == []


def test_another_client_id_needs_confirmation_when_items_exist(alice, fake_plaid):
    credentials = make_credentials(alice)
    make_item(credentials)
    with pytest.raises(ValidationError) as raised:
        services.replace_keys(Actor.for_user(alice), credentials, NEW_CLIENT_ID, NEW_SECRET)
    assert "disconnect" in raised.value.message_dict
    assert PlaidCredentials.objects.get(pk=credentials.pk).client_id == CLIENT_ID
    assert fake_plaid.validated == [] and fake_plaid.removed == []


def test_another_client_id_without_items_needs_no_confirmation(alice, fake_plaid):
    credentials = make_credentials(alice)
    services.replace_keys(Actor.for_user(alice), credentials, NEW_CLIENT_ID, NEW_SECRET)
    assert PlaidCredentials.objects.get(pk=credentials.pk).client_id == NEW_CLIENT_ID


def test_another_client_id_revokes_old_items_with_the_old_keys(alice, fake_plaid):
    credentials = make_credentials(alice)
    make_item(credentials, 1)
    make_item(credentials, 2)
    services.replace_keys(
        Actor.for_user(alice), credentials, NEW_CLIENT_ID, NEW_SECRET, disconnect=True
    )
    assert sorted(fake_plaid.removed) == [
        (CLIENT_ID, SECRET, "access-sandbox-token-1"),
        (CLIENT_ID, SECRET, "access-sandbox-token-2"),
    ]
    assert not PlaidItem.objects.exists()
    fresh = PlaidCredentials.objects.get(pk=credentials.pk)
    assert (fresh.client_id, fresh.secret) == (NEW_CLIENT_ID, NEW_SECRET)
    assert AuditEvent.objects.filter(user=alice, action="revoke").count() == 2
    assert "access-sandbox" not in audit_text(alice)


def test_rejected_new_keys_revoke_nothing(alice, fake_plaid):
    credentials = make_credentials(alice)
    make_item(credentials)
    fake_plaid.status = Status.INVALID
    with pytest.raises(ValidationError, match="Plaid rejected"):
        services.replace_keys(
            Actor.for_user(alice), credentials, NEW_CLIENT_ID, NEW_SECRET, disconnect=True
        )
    assert fake_plaid.removed == []
    assert PlaidItem.objects.count() == 1
    assert PlaidCredentials.objects.get(pk=credentials.pk).client_id == CLIENT_ID


def test_replace_uses_the_stored_keys_not_the_passed_instance(alice, fake_plaid):
    credentials = make_credentials(alice)
    make_item(credentials)
    credentials.client_id = NEW_CLIENT_ID  # e.g. a form that changed the instance
    services.replace_keys(
        Actor.for_user(alice), credentials, NEW_CLIENT_ID, NEW_SECRET, disconnect=True
    )
    assert fake_plaid.removed == [(CLIENT_ID, SECRET, "access-sandbox-token-1")]


def test_replace_another_users_keys_is_denied(alice, bob, fake_plaid):
    credentials = make_credentials(alice)
    with pytest.raises(PermissionDenied):
        services.replace_keys(Actor.for_user(bob), credentials, CLIENT_ID, NEW_SECRET)
    assert fake_plaid.validated == []


# revoking


def test_item_plaid_refuses_is_deleted_and_audited_with_the_code(alice, fake_plaid):
    credentials = make_credentials(alice)
    make_item(credentials, 1)
    make_item(credentials, 2)
    fake_plaid.remove_errors["access-sandbox-token-1"] = client.PlaidError(
        "INVALID_API_KEYS", "INVALID_API_KEYS"
    )
    services.revoke_items(Actor.for_user(alice), credentials)
    assert not PlaidItem.objects.exists()
    refused = AuditEvent.objects.get(user=alice, action="delete")
    assert refused.changes == {"plaid_error": {"old": None, "new": "INVALID_API_KEYS"}}
    assert AuditEvent.objects.filter(user=alice, action="revoke").count() == 1


def test_unreachable_plaid_stops_revoking_and_keeps_the_rest(alice, fake_plaid):
    credentials = make_credentials(alice)
    for n in (1, 2, 3):
        make_item(credentials, n)
    fake_plaid.remove_errors["access-sandbox-token-2"] = client.Unreachable()
    with pytest.raises(ValidationError, match="Couldn't reach Plaid to disconnect"):
        services.delete_credentials(Actor.for_user(alice), credentials)
    assert PlaidCredentials.objects.filter(pk=credentials.pk).exists()
    remaining = set(PlaidItem.objects.values_list("access_token", flat=True))
    # Item 1 (revoked before the outage) stays deleted; the rest wait for the next try.
    assert remaining == {"access-sandbox-token-2", "access-sandbox-token-3"}


# check_again and delete


def test_check_again_updates_the_status(alice, fake_plaid):
    credentials = make_credentials(alice, "production", status=Status.SANDBOX_ONLY)
    before = credentials.validated_at
    services.check_again(Actor.for_user(alice), credentials)
    fresh = PlaidCredentials.objects.get(pk=credentials.pk)
    assert fresh.status == Status.CONNECTED
    assert fresh.validated_at > before
    assert fake_plaid.validated == [("production", CLIENT_ID, SECRET)]


def test_check_again_can_find_keys_invalid(alice, fake_plaid):
    credentials = make_credentials(alice)
    fake_plaid.status = Status.INVALID
    services.check_again(Actor.for_user(alice), credentials)
    assert PlaidCredentials.objects.get(pk=credentials.pk).status == Status.INVALID


def test_check_again_unreachable_changes_nothing(alice, fake_plaid):
    credentials = make_credentials(alice)
    fake_plaid.status = client.Unreachable()
    with pytest.raises(ValidationError, match="Couldn't reach Plaid"):
        services.check_again(Actor.for_user(alice), credentials)
    assert PlaidCredentials.objects.get(pk=credentials.pk).validated_at == credentials.validated_at


def test_delete_revokes_every_item_then_deletes(alice, fake_plaid):
    credentials = make_credentials(alice)
    make_item(credentials)
    services.delete_credentials(Actor.for_user(alice), credentials)
    assert fake_plaid.removed == [(CLIENT_ID, SECRET, "access-sandbox-token-1")]
    assert not PlaidCredentials.objects.exists()
    assert AuditEvent.objects.filter(
        user=alice, action="delete", object_type="plaid_sync.plaidcredentials"
    ).exists()


@pytest.mark.parametrize("operation", ["check_again", "delete_credentials", "revoke_items"])
def test_another_users_keys_are_denied(alice, bob, fake_plaid, operation):
    credentials = make_credentials(alice)
    make_item(credentials)
    with pytest.raises(PermissionDenied):
        getattr(services, operation)(Actor.for_user(bob), credentials)
    assert fake_plaid.validated == [] and fake_plaid.removed == []
    assert PlaidItem.objects.count() == 1
