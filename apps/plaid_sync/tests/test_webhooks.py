"""Plaid webhooks: only a webhook signed with Plaid's key (fetched by kid with the item owner's
keys) over this exact body, and recently, is recorded or acted on. Tokens here are signed with a
throwaway P-256 key standing in for Plaid's."""

import base64
import hashlib
import json
import time
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.core.audit import Actor
from apps.plaid_sync import client, webhooks
from apps.plaid_sync.models import ItemStatus, PlaidItem, Status, WebhookEvent
from apps.users.models import User

from .conftest import CLIENT_ID, make_credentials, make_item, sync_page, synced

KID = "6c5516e1-92dc-479e-a8ff-5a51992e0001"
PLAID_KEY = ec.generate_private_key(ec.SECP256R1())
OTHER_KEY = ec.generate_private_key(ec.SECP256R1())


def b64url(number):
    return base64.urlsafe_b64encode(number.to_bytes(32, "big")).rstrip(b"=").decode()


def webhook_key(private=PLAID_KEY, kid=KID, expired_at=None):
    numbers = private.public_key().public_numbers()
    return client.WebhookKey(
        kid=kid,
        alg="ES256",
        kty="EC",
        crv="P-256",
        x=b64url(numbers.x),
        y=b64url(numbers.y),
        expired_at=expired_at,
    )


def body_for(item, webhook_type="TRANSACTIONS", webhook_code="SYNC_UPDATES_AVAILABLE", **fields):
    payload = {
        "webhook_type": webhook_type,
        "webhook_code": webhook_code,
        "item_id": item.item_id,
        "environment": "sandbox",
    } | fields
    return json.dumps(payload).encode()


def sign(body, *, key=PLAID_KEY, kid=KID, iat=None, claims=None, algorithm="ES256"):
    values = {"iat": int(time.time()) if iat is None else iat}
    if body is not None:
        values["request_body_sha256"] = hashlib.sha256(body).hexdigest()
    return jwt.encode(values | (claims or {}), key, algorithm=algorithm, headers={"kid": kid})


def post(body, token, http=None):
    http = http or Client(enforce_csrf_checks=True)
    headers = {"Plaid-Verification": token} if token is not None else {}
    return http.post(
        reverse("plaid_webhook"), data=body, content_type="application/json", headers=headers
    )


@pytest.fixture
def item(alice):
    return make_item(make_credentials(alice))


@pytest.fixture
def plaid(fake_plaid):
    fake_plaid.webhook_keys[KID] = webhook_key()
    return fake_plaid


def assert_ignored(response, plaid):
    assert response.status_code == 400
    assert response.content == b""
    assert not WebhookEvent.objects.exists()
    assert plaid.sync_calls == [] and plaid.account_calls == []


# --- Verified webhooks ---


@pytest.mark.django_db
def test_sync_updates_available_syncs_the_item_at_once(item, plaid):
    plaid.sync_pages = [sync_page(added=[synced()], next_cursor="cursor-9")]
    body = body_for(item, initial_update_complete=True, historical_update_complete=True)
    response = post(body, sign(body))
    assert response.status_code == 200
    item.refresh_from_db()
    assert item.transactions_cursor == "cursor-9"
    assert item.sync_requested_at is None  # the sync caught up, so the request is answered
    event = WebhookEvent.objects.get()
    assert (event.user, event.item) == (item.user, item)
    assert (event.webhook_type, event.webhook_code, event.error_code) == (
        "TRANSACTIONS",
        "SYNC_UPDATES_AVAILABLE",
        "",
    )
    assert event.processed_at is not None
    # The key was fetched with the item owner's keys.
    assert plaid.webhook_key_calls == [(CLIENT_ID, KID)]


@pytest.mark.django_db
def test_a_sync_that_runs_out_of_time_leaves_the_request_for_later(item, plaid, monkeypatch):
    monkeypatch.setattr(webhooks, "SYNC_SECONDS", 0)
    body = body_for(item)
    assert post(body, sign(body)).status_code == 200
    item.refresh_from_db()
    assert item.sync_requested_at is not None
    assert plaid.sync_calls == []


@pytest.mark.django_db
@pytest.mark.parametrize(
    "webhook_type", ["HOLDINGS", "INVESTMENTS_TRANSACTIONS"], ids=["holdings", "investments"]
)
def test_investment_updates_request_a_sync(item, plaid, webhook_type):
    body = body_for(item, webhook_type, "DEFAULT_UPDATE")
    assert post(body, sign(body)).status_code == 200
    assert plaid.account_calls  # the sync started
    item.refresh_from_db()
    assert item.sync_requested_at is None


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("status", "keys_status"),
    [
        (ItemStatus.LOGIN_REQUIRED, Status.CONNECTED),
        (ItemStatus.REVOKED, Status.CONNECTED),
        (ItemStatus.OK, Status.INVALID),
    ],
    ids=["login-required", "revoked", "invalid-keys"],
)
def test_items_that_cant_sync_only_record_the_request(item, plaid, status, keys_status):
    PlaidItem.objects.filter(pk=item.pk).update(status=status)
    type(item.credentials).objects.filter(pk=item.credentials_id).update(status=keys_status)
    body = body_for(item)
    assert post(body, sign(body)).status_code == 200
    assert plaid.account_calls == [] and plaid.sync_calls == []
    item.refresh_from_db()
    assert item.sync_requested_at is not None


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("code", "error_code", "status"),
    [
        ("ERROR", "ITEM_LOGIN_REQUIRED", ItemStatus.LOGIN_REQUIRED),
        ("ERROR", "INSTITUTION_DOWN", ItemStatus.ERROR),
        ("USER_PERMISSION_REVOKED", "USER_PERMISSION_REVOKED", ItemStatus.REVOKED),
        ("USER_ACCOUNT_REVOKED", "", ItemStatus.REVOKED),
    ],
)
def test_item_webhooks_set_the_status(item, plaid, code, error_code, status):
    error = {"error_type": "ITEM_ERROR", "error_code": error_code, "error_message": "secret text"}
    body = body_for(item, "ITEM", code, error=error if error_code else None)
    assert post(body, sign(body)).status_code == 200
    item.refresh_from_db()
    assert item.status == status
    event = WebhookEvent.objects.get()
    assert event.error_code == error_code
    # Only type and codes are kept, never Plaid's message or the body.
    assert "secret text" not in str([getattr(event, f.attname) for f in event._meta.fields])


@pytest.mark.django_db
@pytest.mark.parametrize("code", ["PENDING_EXPIRATION", "PENDING_DISCONNECT"])
def test_pending_expiration_sets_the_status_and_consent_expiry(item, plaid, code):
    body = body_for(item, "ITEM", code, consent_expiration_time="2026-11-15T13:25:17.766Z")
    assert post(body, sign(body)).status_code == 200
    item.refresh_from_db()
    assert item.status == ItemStatus.PENDING_EXPIRATION
    assert item.consent_expires_at == datetime(2026, 11, 15, 13, 25, 17, 766000, tzinfo=UTC)


@pytest.mark.django_db
def test_pending_disconnect_without_a_time_keeps_the_known_expiry(item, plaid):
    expires = datetime(2027, 1, 1, tzinfo=UTC)
    PlaidItem.objects.filter(pk=item.pk).update(consent_expires_at=expires)
    body = body_for(item, "ITEM", "PENDING_DISCONNECT", reason="INSTITUTION_MIGRATION")
    assert post(body, sign(body)).status_code == 200
    item.refresh_from_db()
    assert item.consent_expires_at == expires


@pytest.mark.django_db
def test_login_repaired_sets_the_item_back_to_ok(item, plaid):
    PlaidItem.objects.filter(pk=item.pk).update(status=ItemStatus.LOGIN_REQUIRED)
    body = body_for(item, "ITEM", "LOGIN_REPAIRED")
    assert post(body, sign(body)).status_code == 200
    item.refresh_from_db()
    assert item.status == ItemStatus.OK


@pytest.mark.django_db
def test_other_webhooks_are_recorded_and_change_nothing(item, plaid):
    body = body_for(item, "ITEM", "WEBHOOK_UPDATE_ACKNOWLEDGED", new_webhook_url="https://x.test")
    assert post(body, sign(body)).status_code == 200
    item.refresh_from_db()
    assert (item.status, item.sync_requested_at) == (ItemStatus.OK, None)
    event = WebhookEvent.objects.get()
    assert event.webhook_code == "WEBHOOK_UPDATE_ACKNOWLEDGED"
    assert event.processed_at is not None
    assert plaid.account_calls == []


@pytest.mark.django_db
def test_codes_are_cut_to_plaids_shape(item, plaid):
    body = body_for(item, "item<script>", "x" * 80)
    assert post(body, sign(body)).status_code == 200
    event = WebhookEvent.objects.get()
    assert event.webhook_type == "ITEMSCRIPT"
    assert event.webhook_code == "X" * 50


@pytest.mark.django_db
def test_the_signing_key_is_cached(alice, item, plaid):
    for _ in range(2):
        body = body_for(item, "ITEM", "LOGIN_REPAIRED")
        assert post(body, sign(body)).status_code == 200
    assert plaid.webhook_key_calls == [(CLIENT_ID, KID)]


@pytest.mark.django_db
def test_a_signature_from_a_few_minutes_ago_is_accepted(item, plaid):
    body = body_for(item, "ITEM", "LOGIN_REPAIRED")
    token = sign(body, iat=int(time.time()) - 4 * 60)
    assert post(body, token).status_code == 200


# --- Unverified webhooks: a bare 400, nothing recorded, nothing synced ---


@pytest.mark.django_db
def test_an_unknown_item_is_ignored_without_asking_plaid(item, plaid):
    body = json.dumps({"webhook_type": "ITEM", "webhook_code": "ERROR", "item_id": "nope"}).encode()
    assert_ignored(post(body, sign(body)), plaid)
    assert plaid.webhook_key_calls == []


@pytest.mark.django_db
def test_an_inactive_owners_item_is_ignored(item, plaid):
    User.objects.filter(pk=item.user_id).update(is_active=False)
    body = body_for(item)
    assert_ignored(post(body, sign(body)), plaid)


@pytest.mark.django_db
@pytest.mark.parametrize("token", [None, "", "not-a-jwt", "a.b.c"])
def test_a_missing_or_malformed_token_is_ignored(item, plaid, token):
    assert_ignored(post(body_for(item), token), plaid)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "body",
    [b"not json", b"[]", b'{"item_id": 5}', b'{"item_id": ""}'],
    ids=["not-json", "list", "number", "empty"],
)
def test_a_body_without_an_item_is_ignored(item, plaid, body):
    assert_ignored(post(body, sign(body)), plaid)


@pytest.mark.django_db
def test_a_symmetric_algorithm_is_refused_before_any_key_is_fetched(item, plaid):
    body = body_for(item)
    token = sign(body, key="a-shared-secret-of-thirty-two-bytes!", algorithm="HS256")
    assert_ignored(post(body, token), plaid)
    assert plaid.webhook_key_calls == []


@pytest.mark.django_db
def test_an_unsigned_token_is_refused(item, plaid):
    body = body_for(item)
    token = sign(body, key=None, algorithm="none")
    assert_ignored(post(body, token), plaid)


@pytest.mark.django_db
def test_a_token_signed_with_another_key_is_refused(item, plaid):
    body = body_for(item)
    assert_ignored(post(body, sign(body, key=OTHER_KEY)), plaid)


@pytest.mark.django_db
@pytest.mark.parametrize("kid", ["unknown-kid", "../../etc", "x" * 101])
def test_a_kid_plaid_doesnt_know_or_a_strange_one_is_refused(item, plaid, kid):
    body = body_for(item)
    assert_ignored(post(body, sign(body, kid=kid)), plaid)


@pytest.mark.django_db
def test_a_strange_kid_is_never_sent_to_plaid(item, plaid):
    body = body_for(item)
    post(body, sign(body, kid="../../etc"))
    assert plaid.webhook_key_calls == []


@pytest.mark.django_db
def test_a_retired_key_is_refused(item, plaid):
    plaid.webhook_keys[KID] = webhook_key(expired_at=int(time.time()) - 60)
    body = body_for(item)
    assert_ignored(post(body, sign(body)), plaid)


@pytest.mark.django_db
def test_plaid_not_answering_for_the_key_leaves_it_unverified(item, plaid):
    plaid.webhook_keys[KID] = client.Unreachable()
    body = body_for(item)
    assert_ignored(post(body, sign(body)), plaid)
    # Nothing was cached, so Plaid's retry asks again.
    plaid.webhook_keys[KID] = webhook_key()
    assert post(body, sign(body)).status_code == 200


@pytest.mark.django_db
def test_a_changed_body_is_refused(item, plaid):
    signed = body_for(item, "ITEM", "LOGIN_REPAIRED")
    sent = body_for(item, "ITEM", "USER_PERMISSION_REVOKED")
    assert_ignored(post(sent, sign(signed)), plaid)
    item.refresh_from_db()
    assert item.status == ItemStatus.OK


@pytest.mark.django_db
def test_a_token_without_the_body_hash_is_refused(item, plaid):
    body = body_for(item)
    assert_ignored(post(body, sign(None)), plaid)


@pytest.mark.django_db
@pytest.mark.parametrize("age", [6 * 60, -2 * 60], ids=["too-old", "from-the-future"])
def test_a_token_issued_outside_the_window_is_refused(item, plaid, age):
    body = body_for(item)
    assert_ignored(post(body, sign(body, iat=int(time.time()) - age)), plaid)


@pytest.mark.django_db
def test_a_token_without_iat_is_refused(item, plaid):
    body = body_for(item)
    token = jwt.encode(
        {"request_body_sha256": hashlib.sha256(body).hexdigest()},
        PLAID_KEY,
        algorithm="ES256",
        headers={"kid": KID},
    )
    assert_ignored(post(body, token), plaid)


@pytest.mark.django_db
def test_a_body_over_the_limit_is_refused(item, plaid):
    body = body_for(item, padding="x" * webhooks.MAX_BODY_BYTES)
    assert_ignored(post(body, sign(body)), plaid)


@pytest.mark.django_db
def test_only_post_is_allowed(item, plaid):
    assert Client().get(reverse("plaid_webhook")).status_code == 405


@pytest.mark.django_db
def test_a_signed_in_users_session_doesnt_verify_anything(alice, item, plaid):
    http = Client(enforce_csrf_checks=True)
    http.force_login(alice)
    assert_ignored(post(body_for(item), None, http), plaid)


# --- Purge ---


@pytest.mark.django_db
def test_purge_deletes_only_the_users_old_events(alice, bob, item):
    bobs_item = make_item(make_credentials(bob))
    old = WebhookEvent.objects.create(user=alice, item=item, webhook_type="A", webhook_code="B")
    recent = WebhookEvent.objects.create(user=alice, item=item, webhook_type="A", webhook_code="C")
    bobs = WebhookEvent.objects.create(user=bob, item=bobs_item, webhook_type="A", webhook_code="B")
    long_ago = timezone.now() - timedelta(days=91)
    WebhookEvent.objects.filter(pk__in=[old.pk, bobs.pk]).update(created_at=long_ago)
    cutoff = timezone.now() - webhooks.KEEP_EVENTS
    assert webhooks.purge_events(Actor.system(), alice, cutoff) == 1
    assert set(WebhookEvent.objects.values_list("pk", flat=True)) == {recent.pk, bobs.pk}
