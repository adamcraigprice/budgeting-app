import pytest
from django.conf import settings
from django.urls import reverse

from apps.banking.models import Account
from apps.plaid_sync import client
from apps.plaid_sync.models import PlaidItem, Status
from apps.plaid_sync.views import LINK_FRAME, LINK_SCRIPT

from .conftest import make_credentials, make_item

pytestmark = pytest.mark.django_db


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


def link_url(credentials):
    return reverse("plaid_link", args=[credentials.pk])


def directives(response):
    policy = response.headers["Content-Security-Policy"]
    return dict((part.split()[0], part.split()[1:]) for part in policy.split(";") if part.strip())


def test_link_page_allows_plaid_link_and_makes_no_plaid_call(signed_in, alice, fake_plaid):
    response = signed_in.get(link_url(make_credentials(alice)))
    assert response.status_code == 200
    assert LINK_SCRIPT.encode() in response.content
    assert b"js/plaid_link.js" in response.content
    policy = directives(response)
    assert policy["script-src"] == ["'self'", LINK_SCRIPT]
    assert policy["frame-src"] == [LINK_FRAME]
    assert "'unsafe-inline'" not in response.headers["Content-Security-Policy"]
    assert fake_plaid.link_tokens == [] and fake_plaid.validated == []


def test_no_other_page_allows_plaid(signed_in, alice):
    assert "plaid.com" not in str(settings.SECURE_CSP)
    for url in (reverse("plaid_connections"), reverse("account_list"), reverse("home")):
        assert "plaid.com" not in signed_in.get(url).headers["Content-Security-Policy"]


def test_link_page_without_connected_keys_has_no_button(signed_in, alice):
    credentials = make_credentials(alice, status=Status.SANDBOX_ONLY)
    response = signed_in.get(link_url(credentials))
    assert response.status_code == 200
    assert b"Open Plaid Link" not in response.content
    assert "aren't connected" in response.content.decode()


def test_token_step(signed_in, alice, fake_plaid):
    response = signed_in.post(link_url(make_credentials(alice)), {"step": "token"})
    assert response.status_code == 200
    assert response.json() == {"link_token": "link-sandbox-fake"}


def test_token_step_error(signed_in, alice, fake_plaid):
    fake_plaid.errors["link_token"] = client.Unreachable()
    response = signed_in.post(link_url(make_credentials(alice)), {"step": "token"})
    assert response.status_code == 400
    assert "Couldn't reach Plaid" in response.json()["errors"][0]


def test_exchange_step_links_and_reports(signed_in, alice, fake_plaid):
    credentials = make_credentials(alice)
    response = signed_in.post(
        link_url(credentials), {"step": "exchange", "public_token": "public-sandbox-1"}
    )
    assert response.status_code == 200
    assert response.json() == {"redirect": reverse("plaid_connections")}
    assert fake_plaid.exchanged == [(credentials.client_id, "public-sandbox-1")]
    assert PlaidItem.objects.get().accounts.count() == 1

    page = signed_in.get(reverse("plaid_connections")).content.decode()
    assert "Tartan-Dominion Bank of Canada: 1 new account." in page
    assert "Plaid Chequing" in page
    assert reverse("plaid_item_disconnect", args=[PlaidItem.objects.get().pk]) in page
    assert "access-sandbox" not in page


def test_exchange_step_warns_when_accounts_dont_load(signed_in, alice, fake_plaid):
    fake_plaid.errors["accounts"] = client.Unreachable()
    response = signed_in.post(
        link_url(make_credentials(alice)), {"step": "exchange", "public_token": "public-1"}
    )
    assert response.status_code == 200
    page = signed_in.get(reverse("plaid_connections")).content.decode()
    assert "accounts didn&#x27;t load" in page
    assert reverse("plaid_item_refresh", args=[PlaidItem.objects.get().pk]) in page


@pytest.mark.parametrize("public_token", ["", "p" * 201])
def test_exchange_step_needs_a_token(signed_in, alice, fake_plaid, public_token):
    response = signed_in.post(
        link_url(make_credentials(alice)), {"step": "exchange", "public_token": public_token}
    )
    assert response.status_code == 400
    assert fake_plaid.exchanged == []


def test_exchange_step_error(signed_in, alice, fake_plaid):
    fake_plaid.errors["exchange"] = client.PlaidError("INVALID_INPUT", "INVALID_PUBLIC_TOKEN")
    response = signed_in.post(
        link_url(make_credentials(alice)), {"step": "exchange", "public_token": "public-1"}
    )
    assert response.status_code == 400
    assert "INVALID_PUBLIC_TOKEN" in response.json()["errors"][0]
    assert not PlaidItem.objects.exists()


def test_unknown_step(signed_in, alice, fake_plaid):
    response = signed_in.post(link_url(make_credentials(alice)), {"step": "other"})
    assert response.status_code == 400


def test_another_users_keys_reach_no_plaid(client, alice, bob, fake_plaid):
    credentials = make_credentials(alice)
    client.force_login(bob)
    for data in ({"step": "token"}, {"step": "exchange", "public_token": "public-1"}):
        assert client.post(link_url(credentials), data).status_code == 404
    assert fake_plaid.link_tokens == [] and fake_plaid.exchanged == []


def test_connections_page_links_connected_keys_only(signed_in, alice):
    sandbox = make_credentials(alice)
    production = make_credentials(alice, "production", status=Status.SANDBOX_ONLY)
    page = signed_in.get(reverse("plaid_connections")).content.decode()
    assert link_url(sandbox) in page
    assert link_url(production) not in page


def test_refresh(signed_in, alice, fake_plaid):
    item = make_item(make_credentials(alice))
    url = reverse("plaid_item_refresh", args=[item.pk])
    assert signed_in.get(url).status_code == 200
    response = signed_in.post(url, follow=True)
    assert b"1 new account." in response.content
    assert Account.objects.get().plaid_item == item


def test_refresh_error(signed_in, alice, fake_plaid):
    item = make_item(make_credentials(alice))
    fake_plaid.errors["accounts"] = client.Unreachable()
    response = signed_in.post(reverse("plaid_item_refresh", args=[item.pk]), follow=True)
    assert b"load the accounts" in response.content


def test_disconnect(signed_in, alice, fake_plaid):
    credentials = make_credentials(alice)
    item = make_item(credentials)
    Account.objects.create(
        user=alice, name="Linked", type="chequing", source="plaid", plaid_item=item
    )
    url = reverse("plaid_item_disconnect", args=[item.pk])
    assert b"1 account and their history stay" in signed_in.get(url).content
    response = signed_in.post(url, follow=True)
    assert b"Disconnected Bank 1" in response.content
    assert not PlaidItem.objects.exists()
    assert Account.objects.get().plaid_item is None
    assert b"Disconnected accounts" in response.content


def test_disconnect_unreachable(signed_in, alice, fake_plaid):
    item = make_item(make_credentials(alice))
    fake_plaid.remove_errors[item.access_token] = client.Unreachable()
    response = signed_in.post(reverse("plaid_item_disconnect", args=[item.pk]), follow=True)
    assert b"Couldn&#x27;t reach Plaid" in response.content
    assert PlaidItem.objects.exists()
