"""Plaid webhooks: verification, then what each one changes.

The endpoint is public, so nothing is trusted until Plaid's signature checks out. The unverified
body is read only to find the item, whose owner's keys fetch the signing key. Verification is the
ES256 JWT in `Plaid-Verification`: the key named by its `kid` (cached, refused once Plaid has
retired it), a recent `iat`, and a `request_body_sha256` claim that matches the raw body. Only
verified webhooks are recorded (type and codes, never the body) or acted on.
"""

import hashlib
import hmac
import json
import re
from dataclasses import asdict
from datetime import datetime, timedelta

import jwt
from django.core.cache import cache
from django.utils import timezone

from apps.core import services
from apps.core.audit import Actor
from apps.core.timebudget import TimeBudget

from . import client, sync
from .models import ItemStatus, PlaidItem, Status, WebhookEvent

MAX_BODY_BYTES = 64 * 1024
# How old a signature may be, and how far ahead of our clock Plaid's may run.
MAX_AGE = timedelta(minutes=5)
CLOCK_SKEW = timedelta(minutes=1)
KEY_CACHE_SECONDS = 60 * 60
KID = re.compile(r"[A-Za-z0-9_-]{1,100}")
# Plaid waits about 10 seconds for an answer. Whatever doesn't fit stays requested, and the
# dashboard's stale sync or the daily cron finishes it.
SYNC_SECONDS = 6
KEEP_EVENTS = timedelta(days=90)

SYNC_WEBHOOKS = {
    ("TRANSACTIONS", "SYNC_UPDATES_AVAILABLE"),
    ("HOLDINGS", "DEFAULT_UPDATE"),
    ("INVESTMENTS_TRANSACTIONS", "DEFAULT_UPDATE"),
}
LOGIN_REQUIRED = "ITEM_LOGIN_REQUIRED"
# Items a webhook-triggered sync leaves alone: they need the user first.
NO_SYNC = {ItemStatus.LOGIN_REQUIRED, ItemStatus.REVOKED}


class Unverified(Exception):
    """Not provably from Plaid. The reason is never shown to the caller."""


def receive(body, token, now=None):
    """Verifies a webhook and acts on it. Returns the recorded WebhookEvent; raises Unverified
    when the body, item or signature doesn't check out."""
    now = now or timezone.now()
    payload = _parse(body)
    item = (
        PlaidItem.objects.filter(item_id=payload["item_id"], user__is_active=True)
        .select_related("credentials", "user")
        .first()
    )
    if item is None:
        raise Unverified
    verify(body, token, item.credentials, now)
    return handle(item, payload, now)


def _parse(body):
    if len(body) > MAX_BODY_BYTES:
        raise Unverified
    try:
        payload = json.loads(body)
    except ValueError:
        raise Unverified from None
    if not isinstance(payload, dict):
        raise Unverified
    item_id = payload.get("item_id")
    if not isinstance(item_id, str) or not item_id or len(item_id) > 100:
        raise Unverified
    return payload


def verify(body, token, credentials, now):
    """Raises Unverified unless `token` is Plaid's ES256 signature over this `body`."""
    if not token:
        raise Unverified
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        raise Unverified from None
    kid = header.get("kid")
    # Only ES256: a token can't pick a weaker algorithm (or "none") for itself.
    if header.get("alg") != "ES256" or not isinstance(kid, str) or not KID.fullmatch(kid):
        raise Unverified
    key = _signing_key(credentials, kid)
    if key.expired_at is not None and key.expired_at <= now.timestamp():
        raise Unverified
    try:
        public_key = jwt.PyJWK(asdict(key) | {"use": "sig"}, algorithm="ES256").key
        claims = jwt.decode(
            token,
            public_key,
            algorithms=["ES256"],
            options={"require": ["iat", "request_body_sha256"], "verify_iat": False},
        )
    except jwt.PyJWTError:
        raise Unverified from None
    issued = claims["iat"]
    if not isinstance(issued, int | float) or isinstance(issued, bool):
        raise Unverified
    age = now - datetime.fromtimestamp(issued, tz=now.tzinfo)
    if age > MAX_AGE or age < -CLOCK_SKEW:
        raise Unverified
    claimed = claims["request_body_sha256"]
    actual = hashlib.sha256(body).hexdigest()
    if not isinstance(claimed, str) or not hmac.compare_digest(claimed.encode(), actual.encode()):
        raise Unverified


def _signing_key(credentials, kid):
    """Plaid's public key `kid`, cached per environment. Plaid failing to answer leaves the
    webhook unverified, and Plaid sends it again later."""
    cache_key = f"plaid-webhook-key:{credentials.environment}:{kid}"
    key = cache.get(cache_key)
    if key is None:
        try:
            key = client.get_webhook_verification_key(credentials, kid)
        except (client.Unreachable, client.PlaidError):
            raise Unverified from None
        if key.kid != kid:
            raise Unverified
        cache.set(cache_key, key, KEY_CACHE_SECONDS)
    return key


def handle(item, payload, now):
    """Records a verified webhook and applies it: new data requests a sync (tried at once
    for a few seconds), item webhooks set the item's status."""
    actor = Actor.system()
    kind = _code(payload.get("webhook_type"))
    code = _code(payload.get("webhook_code"))
    error = payload.get("error")
    error_code = _code(error.get("error_code"), 100) if isinstance(error, dict) else ""
    services.check_can_write(actor, item.user)
    event = WebhookEvent.objects.create(
        user=item.user, item=item, webhook_type=kind, webhook_code=code, error_code=error_code
    )
    if (kind, code) in SYNC_WEBHOOKS:
        services.update(actor, item, sync_requested_at=now)
        if item.status not in NO_SYNC and item.credentials.status == Status.CONNECTED:
            sync.sync_item(actor, item, TimeBudget(SYNC_SECONDS))
    elif kind == "ITEM":
        _item_webhook(actor, item, code, error_code, payload)
    event.processed_at = timezone.now()
    event.save(update_fields=["processed_at", "updated_at"])
    return event


def _item_webhook(actor, item, code, error_code, payload):
    if code == "ERROR":
        status = ItemStatus.LOGIN_REQUIRED if error_code == LOGIN_REQUIRED else ItemStatus.ERROR
        services.update(actor, item, status=status)
    elif code in {"PENDING_EXPIRATION", "PENDING_DISCONNECT"}:
        fields = {"status": ItemStatus.PENDING_EXPIRATION}
        expires = _datetime(payload.get("consent_expiration_time"))
        if expires is not None:
            fields["consent_expires_at"] = expires
        services.update(actor, item, **fields)
    elif code in {"USER_PERMISSION_REVOKED", "USER_ACCOUNT_REVOKED"}:
        services.update(actor, item, status=ItemStatus.REVOKED)
    elif code == "LOGIN_REPAIRED":
        services.update(actor, item, status=ItemStatus.OK)


def _code(value, length=50):
    """Plaid's codes are short upper-case words; anything else is cut down to that shape."""
    if not isinstance(value, str):
        return ""
    return re.sub(r"[^A-Z0-9_]", "", value.upper())[:length]


def _datetime(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if timezone.is_aware(parsed) else None


def purge_events(actor, user, older_than):
    """Deletes the user's webhook events recorded before `older_than` (the daily cron calls
    this). They're a log, like audit events, so the purge itself isn't audited. Returns how
    many."""
    services.check_can_write(actor, user)
    deleted, _ = WebhookEvent.objects.filter(user=user, created_at__lt=older_than).delete()
    return deleted
