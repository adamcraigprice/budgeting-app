from dataclasses import dataclass, field

import pytest
from django.utils import timezone

from apps.plaid_sync import client
from apps.plaid_sync.models import PlaidCredentials, PlaidItem, Status

CLIENT_ID = "aaaaaaaaaaaaaaaaaaaa1234"
SECRET = "ssssssssssssssssssssssssssabcd"
NEW_CLIENT_ID = "bbbbbbbbbbbbbbbbbbbb5678"
NEW_SECRET = "ttttttttttttttttttttttttttwxyz"


@dataclass
class FakePlaid:
    """Stands in for client.validate and client.remove_item. `status` is what validate answers
    (or an exception to raise); `remove_errors` maps an access token to an exception."""

    status: object = Status.CONNECTED
    remove_errors: dict = field(default_factory=dict)
    validated: list = field(default_factory=list)
    removed: list = field(default_factory=list)

    def validate(self, environment, client_id, secret):
        self.validated.append((environment, client_id, secret))
        if isinstance(self.status, Exception):
            raise self.status
        return self.status

    def remove_item(self, credentials, access_token):
        error = self.remove_errors.get(access_token)
        if error:
            raise error
        self.removed.append((credentials.client_id, credentials.secret, access_token))


@pytest.fixture
def fake_plaid(monkeypatch):
    fake = FakePlaid()
    monkeypatch.setattr(client, "validate", fake.validate)
    monkeypatch.setattr(client, "remove_item", fake.remove_item)
    return fake


def make_credentials(user, environment="sandbox", client_id=CLIENT_ID, secret=SECRET, **fields):
    fields.setdefault("status", Status.CONNECTED)
    return PlaidCredentials.objects.create(
        user=user,
        environment=environment,
        client_id=client_id,
        secret=secret,
        validated_at=timezone.now(),
        **fields,
    )


def make_item(credentials, n=1):
    return PlaidItem.objects.create(
        user=credentials.user,
        credentials=credentials,
        item_id=f"item-{credentials.pk}-{n}",
        access_token=f"access-sandbox-token-{n}",
        institution_name=f"Bank {n}",
    )
