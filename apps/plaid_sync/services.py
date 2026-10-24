"""Writes to Plaid credentials and items. Every function takes an Actor and audits through core.

Keys are checked with Plaid before they're stored, and keys Plaid rejects are never saved.
Revoking items talks to Plaid, which can't be rolled back, so each item is deleted in its own
transaction as soon as Plaid answers: a revoke cut short by an outage resumes on the next try.
"""

import hmac

from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.core import services

from . import client
from .models import Environment, PlaidCredentials, PlaidItem, Status

UNREACHABLE = "Couldn't reach Plaid to check these keys. Nothing was saved; try again shortly."
REJECTED = (
    "Plaid rejected these keys. Copy the client ID and the {environment} secret from the Keys "
    "page of your Plaid dashboard."
)
CHECK_UNREACHABLE = "Couldn't reach Plaid to check these keys. Try again shortly."
REVOKE_UNREACHABLE = (
    "Couldn't reach Plaid to disconnect your linked institutions. Nothing else changed; "
    "try again shortly."
)
DISCONNECT_NEEDED = (
    "This is a different client ID, so your linked institutions will be disconnected. "
    "Tick the box to confirm."
)


def connect(actor, environment, client_id, secret, *, user=None):
    """Stores new keys for an environment after Plaid accepts them."""
    owner = user or actor.user
    services.check_can_write(actor, owner)
    if PlaidCredentials.objects.filter(user=owner, environment=environment).exists():
        raise ValidationError("Keys for this environment are already saved. Replace them instead.")
    status = _validate(environment, client_id, secret)
    return services.create(
        actor,
        PlaidCredentials,
        user=owner,
        environment=environment,
        client_id=client_id,
        secret=secret,
        status=status,
        validated_at=timezone.now(),
    )


def replace_keys(actor, credentials, client_id, secret, *, disconnect=False):
    """Rotates keys. A new secret for the same client_id keeps the linked items. Another
    client_id's keys can't use the old access tokens, so once the new keys pass, the old items
    are revoked with the old keys, which needs `disconnect` when there are any."""
    stored = PlaidCredentials.objects.get(pk=credentials.pk)
    services.check_can_write(actor, stored.user)
    same_team = hmac.compare_digest(stored.client_id.encode(), client_id.encode())
    if not same_team and stored.items.exists() and not disconnect:
        raise ValidationError({"disconnect": DISCONNECT_NEEDED})
    status = _validate(stored.environment, client_id, secret)
    if not same_team:
        revoke_items(actor, stored)
    return services.update(
        actor,
        credentials,
        client_id=client_id,
        secret=secret,
        status=status,
        validated_at=timezone.now(),
    )


def check_again(actor, credentials):
    """Re-checks the stored keys, e.g. once Plaid grants Production access, or after the keys
    were rotated in the Plaid dashboard."""
    services.check_can_write(actor, credentials.user)
    try:
        status = client.validate(credentials.environment, credentials.client_id, credentials.secret)
    except client.Unreachable:
        raise ValidationError(CHECK_UNREACHABLE) from None
    return services.update(actor, credentials, status=status, validated_at=timezone.now())


def delete_credentials(actor, credentials):
    """Revokes every item made with these keys, then deletes the keys."""
    services.check_can_write(actor, credentials.user)
    revoke_items(actor, credentials)
    services.delete(actor, credentials)


def revoke_items(actor, credentials):
    """Revokes each item at Plaid with the credentials that made it, then deletes it here. When
    Plaid refuses (the item is already gone, or the keys were revoked in the dashboard) there is
    nothing left to revoke from here, so the item is deleted and the audit says why. When Plaid
    can't be reached, stops with a ValidationError; items already done stay done."""
    services.check_can_write(actor, credentials.user)
    for item in PlaidItem.objects.filter(credentials=credentials):
        try:
            client.remove_item(credentials, item.access_token)
        except client.Unreachable:
            raise ValidationError(REVOKE_UNREACHABLE) from None
        except client.PlaidError as error:
            # Deleted, not revoked: the event names Plaid's error code.
            changes = {"plaid_error": {"old": None, "new": error.code}}
            services.delete(actor, item, changes=changes)
        else:
            services.delete(actor, item, action="revoke")


def _validate(environment, client_id, secret):
    try:
        status = client.validate(environment, client_id, secret)
    except client.Unreachable:
        raise ValidationError(UNREACHABLE) from None
    if status == Status.INVALID:
        raise ValidationError(REJECTED.format(environment=Environment(environment).label))
    return status
