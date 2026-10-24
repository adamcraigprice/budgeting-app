import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection
from django.db.models import RestrictedError

from apps.plaid_sync.models import PlaidCredentials, PlaidItem

from .conftest import CLIENT_ID, SECRET, make_credentials, make_item


def test_keys_and_tokens_are_encrypted_at_rest(alice):
    credentials = make_credentials(alice)
    item = make_item(credentials)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT client_id, secret FROM plaid_sync_plaidcredentials WHERE id = %s",
            [credentials.pk.hex],
        )
        stored_id, stored_secret = cursor.fetchone()
        cursor.execute("SELECT access_token FROM plaid_sync_plaiditem WHERE id = %s", [item.pk.hex])
        (stored_token,) = cursor.fetchone()
    assert CLIENT_ID not in stored_id
    assert SECRET not in stored_secret
    assert "access-sandbox" not in stored_token
    fresh = PlaidCredentials.objects.get(pk=credentials.pk)
    assert (fresh.client_id, fresh.secret) == (CLIENT_ID, SECRET)


def test_only_the_last_four_are_hinted(alice):
    credentials = make_credentials(alice)
    assert credentials.client_id_hint == "…1234"
    assert credentials.secret_hint == "…abcd"


def test_one_set_of_keys_per_environment(alice):
    make_credentials(alice, "sandbox")
    make_credentials(alice, "production")
    with pytest.raises(IntegrityError):
        make_credentials(alice, "sandbox")


def test_item_belongs_to_its_credentials_owner(alice, bob):
    credentials = make_credentials(alice)
    item = PlaidItem(
        user=bob, credentials=credentials, item_id="x", access_token="access-sandbox-x"
    )
    with pytest.raises(ValidationError):
        item.full_clean()


def test_credentials_with_items_cant_be_deleted_directly(alice):
    credentials = make_credentials(alice)
    make_item(credentials)
    with pytest.raises(RestrictedError):
        credentials.delete()


def test_deleting_the_user_removes_credentials_and_items(alice):
    make_item(make_credentials(alice))
    alice.delete()
    assert not PlaidCredentials.objects.exists()
    assert not PlaidItem.objects.exists()
