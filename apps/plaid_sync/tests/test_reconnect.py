"""Reconnecting with Link update mode: which items need it, the update-mode token, finishing,
the Reconnect page and the banner on every page."""

from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.banking.models import Account
from apps.core.audit import Actor
from apps.plaid_sync import client, services
from apps.plaid_sync.models import ItemStatus, PlaidItem, Status, needs_reconnect
from apps.plaid_sync.views import LINK_FRAME, LINK_SCRIPT

from .conftest import CLIENT_ID, CONSENT_EXPIRES, make_credentials, make_item, plaid_account

pytestmark = pytest.mark.django_db


def item_with(user, n=1, **fields):
    item = make_item(make_credentials(user) if n == 1 else user.plaidcredentials_set.get(), n)
    PlaidItem.objects.filter(pk=item.pk).update(**fields)
    item.refresh_from_db()
    return item


def reconnect_url(item):
    return reverse("plaid_reconnect", args=[item.pk])


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


# --- Which items need reconnecting ---


@pytest.mark.parametrize(
    "fields, reason",
    [
        ({}, ""),
        ({"status": ItemStatus.ERROR}, ""),
        ({"status": ItemStatus.LOGIN_REQUIRED}, "login_required"),
        ({"status": ItemStatus.REVOKED}, "revoked"),
        ({"status": ItemStatus.PENDING_EXPIRATION}, "expiring"),
        ({"consent_expires_at": timedelta(days=6)}, "expiring"),
        ({"consent_expires_at": timedelta(days=8)}, ""),
        ({"consent_expires_at": -timedelta(hours=1)}, "expired"),
        ({"status": ItemStatus.PENDING_EXPIRATION, "consent_expires_at": -timedelta(1)}, "expired"),
        (
            {"status": ItemStatus.LOGIN_REQUIRED, "consent_expires_at": timedelta(days=1)},
            "login_required",
        ),
    ],
)
def test_reconnect_reason_and_filter_agree(alice, fields, reason):
    fields = {
        name: timezone.now() + value if isinstance(value, timedelta) else value
        for name, value in fields.items()
    }
    item = item_with(alice, **fields)
    assert item.reconnect_reason == reason
    assert PlaidItem.objects.filter(needs_reconnect()).exists() == bool(reason)


# --- The update-mode token ---


def test_reconnect_token_uses_the_items_access_token_and_owners_keys(alice, fake_plaid, settings):
    settings.APP_BASE_URL = "https://budget.example.com"
    item = item_with(alice, status=ItemStatus.LOGIN_REQUIRED)
    assert services.reconnect_token(Actor.for_user(alice), item) == "link-sandbox-update"
    assert fake_plaid.update_tokens == [
        (CLIENT_ID, str(alice.pk), item.access_token, "https://budget.example.com/plaid/webhook/")
    ]
    assert fake_plaid.link_tokens == [] and fake_plaid.exchanged == []


def test_reconnect_token_over_http_sends_no_webhook(alice, fake_plaid, settings):
    settings.APP_BASE_URL = "http://localhost:8000"
    services.reconnect_token(Actor.for_user(alice), item_with(alice))
    assert fake_plaid.update_tokens[0][3] == ""


def test_reconnect_token_unreachable(alice, fake_plaid):
    fake_plaid.errors["update_token"] = client.Unreachable()
    with pytest.raises(ValidationError, match="Couldn't reach Plaid"):
        services.reconnect_token(Actor.for_user(alice), item_with(alice))


def test_reconnect_token_refused_names_the_code_only(alice, fake_plaid):
    fake_plaid.errors["update_token"] = client.PlaidError("INVALID_INPUT", "INVALID_FIELD")
    item = item_with(alice, status=ItemStatus.LOGIN_REQUIRED)
    with pytest.raises(ValidationError) as caught:
        services.reconnect_token(Actor.for_user(alice), item)
    assert caught.value.messages == [services.RECONNECT_FAILED.format(code="INVALID_FIELD")]


def test_revoked_item_plaid_refuses_says_a_new_link_is_needed(alice, fake_plaid):
    fake_plaid.errors["update_token"] = client.PlaidError("ITEM_ERROR", "ITEM_NOT_FOUND")
    item = item_with(alice, status=ItemStatus.REVOKED)
    with pytest.raises(ValidationError, match="only a new link can fix"):
        services.reconnect_token(Actor.for_user(alice), item)
    # Nothing is removed or relinked on the user's behalf.
    item.refresh_from_db()
    assert item.status == ItemStatus.REVOKED
    assert fake_plaid.removed == [] and fake_plaid.link_tokens == []


def test_reconnect_token_needs_connected_keys(alice, fake_plaid):
    item = item_with(alice)
    item.credentials.status = Status.INVALID
    item.credentials.save()
    with pytest.raises(ValidationError, match="aren't connected"):
        services.reconnect_token(Actor.for_user(alice), item)
    assert fake_plaid.update_tokens == []


def test_reconnect_token_for_another_users_item(alice, bob, fake_plaid):
    with pytest.raises(PermissionDenied):
        services.reconnect_token(Actor.for_user(bob), item_with(alice))
    assert fake_plaid.update_tokens == []


# --- Finishing ---


def test_finish_reconnect_reads_accounts_then_marks_ok_and_due(alice, fake_plaid):
    item = item_with(alice, status=ItemStatus.LOGIN_REQUIRED, consent_expires_at=timezone.now())
    fake_plaid.accounts = [plaid_account(), plaid_account("acc-sav", subtype="savings")]
    Account.objects.create(
        user=alice,
        name="Chequing",
        type="chequing",
        source="plaid",
        plaid_item=item,
        plaid_account_id="acc-chq",
    )
    before = timezone.now()
    created, skipped = services.finish_reconnect(Actor.for_user(alice), item)
    item.refresh_from_db()
    assert (created, skipped) == (1, 0)
    assert item.status == ItemStatus.OK
    assert item.consent_expires_at == CONSENT_EXPIRES
    assert item.sync_requested_at >= before
    assert item.reconnect_reason == ""
    # Same item, same access token: nothing exchanged, nothing new linked.
    assert PlaidItem.objects.count() == 1
    assert fake_plaid.exchanged == []
    assert fake_plaid.account_calls == [(CLIENT_ID, item.access_token)]


@pytest.mark.parametrize(
    "error, message",
    [
        (client.PlaidError("ITEM_ERROR", "ITEM_LOGIN_REQUIRED"), "still can't read"),
        (client.Unreachable(), "Couldn't reach Plaid"),
    ],
)
def test_finish_reconnect_keeps_the_status_when_plaid_cant_read(alice, fake_plaid, error, message):
    fake_plaid.errors["accounts"] = error
    item = item_with(alice, status=ItemStatus.LOGIN_REQUIRED)
    with pytest.raises(ValidationError, match=message):
        services.finish_reconnect(Actor.for_user(alice), item)
    item.refresh_from_db()
    assert item.status == ItemStatus.LOGIN_REQUIRED
    assert item.sync_requested_at is None


def test_finish_reconnect_for_another_users_item(alice, bob, fake_plaid):
    item = item_with(alice, status=ItemStatus.LOGIN_REQUIRED)
    with pytest.raises(PermissionDenied):
        services.finish_reconnect(Actor.for_user(bob), item)
    assert fake_plaid.account_calls == []


# --- The Reconnect page ---


def test_reconnect_page_allows_plaid_link_and_makes_no_plaid_call(signed_in, alice, fake_plaid):
    response = signed_in.get(reconnect_url(item_with(alice, status=ItemStatus.LOGIN_REQUIRED)))
    assert response.status_code == 200
    html = response.content.decode()
    assert LINK_SCRIPT in html and "js/plaid_link.js" in html
    assert "Reconnect with Plaid" in html and "Login required" in html
    policy = response.headers["Content-Security-Policy"]
    assert LINK_SCRIPT in policy and LINK_FRAME in policy
    assert fake_plaid.update_tokens == [] and fake_plaid.account_calls == []


def test_reconnect_page_without_connected_keys_has_no_button(signed_in, alice):
    item = item_with(alice)
    item.credentials.status = Status.SANDBOX_ONLY
    item.credentials.save()
    html = signed_in.get(reconnect_url(item)).content.decode()
    assert "Reconnect with Plaid" not in html
    assert "aren't connected" in html


def test_token_step(signed_in, alice, fake_plaid):
    response = signed_in.post(reconnect_url(item_with(alice)), {"step": "token"})
    assert response.status_code == 200
    assert response.json() == {"link_token": "link-sandbox-update"}


def test_token_step_error(signed_in, alice, fake_plaid):
    fake_plaid.errors["update_token"] = client.Unreachable()
    response = signed_in.post(reconnect_url(item_with(alice)), {"step": "token"})
    assert response.status_code == 400
    assert "Couldn't reach Plaid" in response.json()["errors"][0]


def test_exchange_step_finishes_and_reports(signed_in, alice, fake_plaid):
    item = item_with(alice, status=ItemStatus.LOGIN_REQUIRED)
    response = signed_in.post(reconnect_url(item), {"step": "exchange", "public_token": "pub-1"})
    assert response.status_code == 200
    assert response.json() == {"redirect": reverse("plaid_connections")}
    item.refresh_from_db()
    assert item.status == ItemStatus.OK
    assert fake_plaid.exchanged == []
    page = signed_in.get(reverse("plaid_connections")).content.decode()
    assert f"Reconnected {item}." in page


@pytest.mark.parametrize(
    "data", [{"step": "exchange"}, {"step": "exchange", "public_token": "x" * 201}]
)
def test_exchange_step_without_a_public_token(signed_in, alice, fake_plaid, data):
    item = item_with(alice, status=ItemStatus.LOGIN_REQUIRED)
    response = signed_in.post(reconnect_url(item), data)
    assert response.status_code == 400
    assert fake_plaid.account_calls == []
    item.refresh_from_db()
    assert item.status == ItemStatus.LOGIN_REQUIRED


def test_unknown_step(signed_in, alice, fake_plaid):
    response = signed_in.post(reconnect_url(item_with(alice)), {"step": "other"})
    assert response.status_code == 400


def test_another_users_item_is_a_404_and_reaches_no_plaid(client, alice, bob, fake_plaid):
    item = item_with(alice, status=ItemStatus.LOGIN_REQUIRED)
    client.force_login(bob)
    assert client.get(reconnect_url(item)).status_code == 404
    assert client.post(reconnect_url(item), {"step": "token"}).status_code == 404
    assert fake_plaid.update_tokens == [] and fake_plaid.account_calls == []


# --- The banner ---


def banner(response):
    html = response.content.decode()
    start = html.find('aria-label="Bank connections that need you"')
    return "" if start < 0 else html[start : html.find("</section>", start)]


@pytest.mark.parametrize(
    "fields, text",
    [
        ({"status": ItemStatus.LOGIN_REQUIRED}, "needs you to sign in again"),
        ({"status": ItemStatus.REVOKED}, "was revoked"),
        ({"status": ItemStatus.PENDING_EXPIRATION}, "expires soon"),
        ({"consent_expires_at": timedelta(days=3)}, "expires on"),
        ({"consent_expires_at": -timedelta(days=1)}, "has expired"),
    ],
)
def test_banner_on_every_page_links_to_reconnect(signed_in, alice, fields, text):
    fields = {
        name: timezone.now() + value if isinstance(value, timedelta) else value
        for name, value in fields.items()
    }
    item = item_with(alice, **fields)
    for url in (reverse("account_list"), reverse("plaid_connections")):
        shown = banner(signed_in.get(url))
        assert text in shown and str(item) in shown
        assert reconnect_url(item) in shown


def test_home_lists_it_under_needs_you_instead_of_the_banner(signed_in, alice):
    item = item_with(alice, status=ItemStatus.LOGIN_REQUIRED)
    response = signed_in.get(reverse("home"))
    assert banner(response) == ""
    html = response.content.decode()
    assert html.count(f'href="{reconnect_url(item)}"') == 1
    assert 'data-need="reconnect"' in html


@pytest.mark.parametrize("status", [ItemStatus.OK, ItemStatus.ERROR])
def test_no_banner_for_working_items(signed_in, alice, status):
    item_with(alice, status=status, consent_expires_at=timezone.now() + timedelta(days=30))
    assert banner(signed_in.get(reverse("account_list"))) == ""
    assert 'data-need="reconnect"' not in signed_in.get(reverse("home")).content.decode()


def test_no_banner_for_another_users_items(signed_in, bob):
    item_with(bob, status=ItemStatus.LOGIN_REQUIRED)
    assert banner(signed_in.get(reverse("account_list"))) == ""
    assert 'data-need="reconnect"' not in signed_in.get(reverse("home")).content.decode()


def test_no_banner_on_the_reconnect_page_or_signed_out(client, alice):
    item = item_with(alice, status=ItemStatus.LOGIN_REQUIRED)
    assert banner(client.get(reverse("account_login"))) == ""
    client.force_login(alice)
    assert banner(client.get(reconnect_url(item))) == ""


def test_banner_is_one_query(signed_in, alice, django_assert_num_queries):
    from apps.plaid_sync.context_processors import reconnect_banner

    item_with(alice, status=ItemStatus.LOGIN_REQUIRED)
    request = signed_in.get(reverse("home")).wsgi_request
    with django_assert_num_queries(1):
        assert len(reconnect_banner(request)["reconnect_items"]) == 1


def test_connections_page_offers_reconnect(signed_in, alice):
    item = item_with(alice, status=ItemStatus.PENDING_EXPIRATION, consent_expires_at=None)
    html = signed_in.get(reverse("plaid_connections")).content.decode()
    assert "Consent expiring" in html
    assert f'class="button small primary" href="{reconnect_url(item)}"' in html


def test_connections_page_hides_reconnect_without_connected_keys(signed_in, alice):
    item = item_with(alice)
    item.credentials.status = Status.INVALID
    item.credentials.save()
    html = signed_in.get(reverse("plaid_connections")).content.decode()
    assert f'href="{reconnect_url(item)}"' not in html
