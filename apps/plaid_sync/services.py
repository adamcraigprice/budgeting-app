"""Writes to Plaid credentials and items. Every function takes an Actor and audits through core.

Keys are checked with Plaid before they're stored, and keys Plaid rejects are never saved.
Revoking items talks to Plaid, which can't be rolled back, so each item is deleted in its own
transaction as soon as Plaid answers: a revoke cut short by an outage resumes on the next try.
"""

import hmac
from dataclasses import dataclass

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.banking import services as banking_services
from apps.banking.models import Account, Source
from apps.core import services

from . import balances, client, mapping
from .models import Environment, ItemStatus, PlaidCredentials, PlaidItem, Status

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
NOT_CONNECTED = "These keys aren't connected. Check them again or replace them first."
LINK_UNREACHABLE = "Couldn't reach Plaid. Nothing was linked; try again shortly."
LINK_FAILED = "Plaid couldn't finish linking ({code}). Nothing was linked; try linking again."
ACCOUNTS_UNREACHABLE = "Couldn't reach Plaid to load the accounts. Try again shortly."
ACCOUNTS_FAILED = "Plaid couldn't load the accounts ({code}). Try again shortly."
RECONNECT_UNREACHABLE = "Couldn't reach Plaid. Nothing changed; try reconnecting again shortly."
RECONNECT_FAILED = "Plaid couldn't reconnect this bank ({code}). Nothing changed; try again."
RECONNECT_NEEDS_NEW_LINK = (
    "Plaid can't reconnect this bank ({code}): access was revoked in a way only a new link can "
    "fix. Disconnect it, then use Link an institution. Its accounts and history stay here."
)
RECONNECT_NOT_FINISHED = "Plaid still can't read this bank ({code}). Try reconnecting again."
# Where the webhooks task's endpoint will live; Plaid is told about it when linking.
WEBHOOK_PATH = "/plaid/webhook/"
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
    can't be reached, stops with a ValidationError; items already done stay done. Their accounts
    stay, unlinked."""
    services.check_can_write(actor, credentials.user)
    for item in PlaidItem.objects.filter(credentials=credentials):
        revoke_item(actor, item)


def revoke_item(actor, item):
    """Revokes one item (see revoke_items)."""
    services.check_can_write(actor, item.user)
    try:
        client.remove_item(item.credentials, item.access_token)
    except client.Unreachable:
        raise ValidationError(REVOKE_UNREACHABLE) from None
    except client.PlaidError as error:
        # Deleted, not revoked: the event names Plaid's error code.
        changes = {"plaid_error": {"old": None, "new": error.code}}
        services.delete(actor, item, changes=changes)
    else:
        services.delete(actor, item, action="revoke")


def link_token(actor, credentials):
    """A link token for Plaid Link with these keys, telling Plaid our webhook URL when the app
    has a public https address (ngrok in dev, production)."""
    services.check_can_write(actor, credentials.user)
    _require_connected(credentials)
    try:
        return client.create_link_token(credentials, str(credentials.user_id), webhook_url())
    except client.Unreachable:
        raise ValidationError(LINK_UNREACHABLE) from None
    except client.PlaidError as error:
        raise ValidationError(LINK_FAILED.format(code=error.code)) from None


def reconnect_token(actor, item):
    """A link token that opens Link in update mode for this item: a new bank login, renewed
    consent or restored access, never a new item (removing one doesn't free a Trial slot)."""
    services.check_can_write(actor, item.user)
    _require_connected(item.credentials)
    try:
        return client.create_update_link_token(
            item.credentials, str(item.user_id), item.access_token, webhook_url()
        )
    except client.Unreachable:
        raise ValidationError(RECONNECT_UNREACHABLE) from None
    except client.PlaidError as error:
        if item.status == ItemStatus.REVOKED:
            raise ValidationError(RECONNECT_NEEDS_NEW_LINK.format(code=error.code)) from None
        raise ValidationError(RECONNECT_FAILED.format(code=error.code)) from None


def finish_reconnect(actor, item):
    """After Link's update mode succeeds: the access token is unchanged, so nothing is
    exchanged. Reading the item's accounts again proves Plaid can use it, refreshes the consent
    expiry and adds any account now shared; only then is the item ok again and asked to sync.
    Returns (created, skipped) as refresh_accounts does."""
    services.check_can_write(actor, item.user)
    _require_connected(item.credentials)
    info, accounts = _get_accounts(item, RECONNECT_UNREACHABLE, RECONNECT_NOT_FINISHED)
    with transaction.atomic():
        created, skipped = _save_accounts(actor, item, info, accounts)
        services.update(actor, item, status=ItemStatus.OK, sync_requested_at=timezone.now())
    return created, skipped


def webhook_url():
    base = settings.APP_BASE_URL.rstrip("/")
    return base + WEBHOOK_PATH if base.startswith("https://") else ""


@dataclass
class LinkResult:
    item: PlaidItem
    created: int = 0
    skipped: int = 0
    # Set when the item was saved but its accounts couldn't be loaded yet.
    error: str = ""


def link_item(actor, credentials, public_token):
    """Exchanges Link's public token and saves the item at once, in its own transaction: from
    here Plaid counts it (the Trial plan allows 10), so a later failure mustn't lose the token.
    Then loads its accounts; if that fails, the item is kept and `error` says so."""
    services.check_can_write(actor, credentials.user)
    _require_connected(credentials)
    try:
        linked = client.exchange_public_token(credentials, public_token)
    except client.Unreachable:
        raise ValidationError(LINK_UNREACHABLE) from None
    except client.PlaidError as error:
        raise ValidationError(LINK_FAILED.format(code=error.code)) from None
    item = services.create(
        actor,
        PlaidItem,
        user=credentials.user,
        credentials=credentials,
        item_id=linked.item_id,
        access_token=linked.access_token,
        status=ItemStatus.OK,
    )
    try:
        created, skipped = refresh_accounts(actor, item)
    except ValidationError as error:
        return LinkResult(item, error=" ".join(error.messages))
    return LinkResult(item, created, skipped)


def refresh_accounts(actor, item):
    """Loads the item's institution and accounts from Plaid and creates an Account for each
    one not yet mapped (accounts already mapped are left as the user edited them), then records
    today's balances. Accounts in a currency other than CAD or USD are skipped. Returns
    (created, skipped)."""
    services.check_can_write(actor, item.user)
    info, accounts = _get_accounts(item, ACCOUNTS_UNREACHABLE, ACCOUNTS_FAILED)
    with transaction.atomic():
        return _save_accounts(actor, item, info, accounts)


def _get_accounts(item, unreachable, failed):
    try:
        return client.get_accounts(item.credentials, item.access_token)
    except client.Unreachable:
        raise ValidationError(unreachable) from None
    except client.PlaidError as error:
        raise ValidationError(failed.format(code=error.code)) from None


def _save_accounts(actor, item, info, accounts):
    created = skipped = 0
    services.update(
        actor,
        item,
        institution_id=info.institution_id,
        institution_name=mapping.clean_text(info.institution_name)[:100],
        products=info.products,
        consent_expires_at=info.consent_expires_at,
    )
    mapped = set(Account.objects.filter(plaid_item=item).values_list("plaid_account_id", flat=True))
    for account in accounts:
        if account.account_id in mapped:
            continue
        fields = mapping.account_fields(account, item.institution_name)
        if fields is None:
            skipped += 1
            continue
        banking_services.create_account(
            actor,
            user=item.user,
            source=Source.PLAID,
            plaid_item=item,
            plaid_account_id=account.account_id,
            **fields,
        )
        created += 1
    balances.record_balances(actor, item, accounts)
    return created, skipped


def _require_connected(credentials):
    if credentials.status != Status.CONNECTED:
        raise ValidationError(NOT_CONNECTED)


def _validate(environment, client_id, secret):
    try:
        status = client.validate(environment, client_id, secret)
    except client.Unreachable:
        raise ValidationError(UNREACHABLE) from None
    if status == Status.INVALID:
        raise ValidationError(REJECTED.format(environment=Environment(environment).label))
    return status
