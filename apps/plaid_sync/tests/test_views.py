import pytest
from django.urls import reverse

from apps.plaid_sync import client
from apps.plaid_sync.models import PlaidCredentials, PlaidItem, Status

from .conftest import CLIENT_ID, NEW_CLIENT_ID, NEW_SECRET, SECRET, make_credentials, make_item

pytestmark = pytest.mark.django_db


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


def test_connections_page_offers_both_environments(signed_in):
    response = signed_in.get(reverse("plaid_connections"))
    assert response.status_code == 200
    assert reverse("plaid_credentials_create", args=["sandbox"]).encode() in response.content
    assert reverse("plaid_credentials_create", args=["production"]).encode() in response.content


def test_connections_page_shows_only_hints_of_your_own_keys(signed_in, alice, bob):
    make_credentials(alice, "sandbox", status=Status.SANDBOX_ONLY)
    make_credentials(bob, "production", client_id="zzzzzzzzzzzzzzzzzzzz9999")
    html = signed_in.get(reverse("plaid_connections")).content.decode()
    assert "…1234" in html and "…abcd" in html
    assert CLIENT_ID not in html and SECRET not in html
    assert "Sandbox only" in html
    assert "…9999" not in html
    assert reverse("plaid_credentials_create", args=["production"]) in html


def test_connect_page_and_save(signed_in, alice, fake_plaid):
    url = reverse("plaid_credentials_create", args=["sandbox"])
    form = signed_in.get(url)
    assert form.status_code == 200
    assert b'type="password"' in form.content
    response = signed_in.post(url, {"client_id": CLIENT_ID, "secret": SECRET}, follow=True)
    assert response.redirect_chain[-1][0] == reverse("plaid_connections")
    assert b"Plaid accepted these keys." in response.content
    credentials = PlaidCredentials.objects.get(user=alice)
    assert (credentials.environment, credentials.secret) == ("sandbox", SECRET)


def test_rejected_keys_show_a_form_error_and_are_not_echoed(signed_in, fake_plaid):
    fake_plaid.status = Status.INVALID
    response = signed_in.post(
        reverse("plaid_credentials_create", args=["sandbox"]),
        {"client_id": CLIENT_ID, "secret": SECRET},
    )
    assert response.status_code == 200
    assert b"Plaid rejected these keys" in response.content
    assert SECRET.encode() not in response.content
    assert CLIENT_ID.encode() not in response.content
    assert not PlaidCredentials.objects.exists()


def test_badly_formatted_keys_never_reach_plaid(signed_in, fake_plaid):
    response = signed_in.post(
        reverse("plaid_credentials_create", args=["sandbox"]),
        {"client_id": "not a key!", "secret": "short"},
    )
    assert response.status_code == 200
    assert fake_plaid.validated == []


def test_unknown_environment_is_404(signed_in):
    assert signed_in.get(reverse("plaid_credentials_create", args=["staging"])).status_code == 404


def test_connect_page_for_a_saved_environment_goes_to_replace(signed_in, alice):
    credentials = make_credentials(alice)
    response = signed_in.get(reverse("plaid_credentials_create", args=["sandbox"]))
    assert response.url == reverse("plaid_credentials_replace", args=[credentials.pk])


def test_replace_asks_about_disconnecting_only_with_items(signed_in, alice):
    credentials = make_credentials(alice)
    url = reverse("plaid_credentials_replace", args=[credentials.pk])
    assert b'name="disconnect"' not in signed_in.get(url).content
    make_item(credentials)
    assert b'name="disconnect"' in signed_in.get(url).content


def test_replace_with_another_client_id_and_items(signed_in, alice, fake_plaid):
    credentials = make_credentials(alice)
    make_item(credentials)
    url = reverse("plaid_credentials_replace", args=[credentials.pk])
    data = {"client_id": NEW_CLIENT_ID, "secret": NEW_SECRET}
    response = signed_in.post(url, data)
    assert response.status_code == 200
    assert b"Tick the box to confirm" in response.content
    response = signed_in.post(url, {**data, "disconnect": "on"})
    assert response.url == reverse("plaid_connections")
    assert not PlaidItem.objects.exists()
    assert PlaidCredentials.objects.get(pk=credentials.pk).client_id == NEW_CLIENT_ID


def test_check_again(signed_in, alice, fake_plaid):
    credentials = make_credentials(alice, "production", status=Status.SANDBOX_ONLY)
    url = reverse("plaid_credentials_check", args=[credentials.pk])
    assert signed_in.get(url).status_code == 200
    response = signed_in.post(url, follow=True)
    assert b"Plaid accepted these keys." in response.content
    assert PlaidCredentials.objects.get(pk=credentials.pk).status == Status.CONNECTED


def test_check_again_unreachable_shows_a_message(signed_in, alice, fake_plaid):
    credentials = make_credentials(alice)
    fake_plaid.status = client.Unreachable()
    response = signed_in.post(
        reverse("plaid_credentials_check", args=[credentials.pk]), follow=True
    )
    assert b"Couldn&#x27;t reach Plaid" in response.content


def test_delete(signed_in, alice, fake_plaid):
    credentials = make_credentials(alice)
    make_item(credentials)
    url = reverse("plaid_credentials_delete", args=[credentials.pk])
    assert b"1 institution linked" in signed_in.get(url).content
    response = signed_in.post(url, follow=True)
    assert b"Deleted your Plaid Sandbox keys." in response.content
    assert not PlaidCredentials.objects.exists()
    assert len(fake_plaid.removed) == 1


def test_delete_unreachable_keeps_the_keys(signed_in, alice, fake_plaid):
    credentials = make_credentials(alice)
    make_item(credentials)
    fake_plaid.remove_errors["access-sandbox-token-1"] = client.Unreachable()
    response = signed_in.post(
        reverse("plaid_credentials_delete", args=[credentials.pk]), follow=True
    )
    assert b"Couldn&#x27;t reach Plaid to disconnect" in response.content
    assert PlaidCredentials.objects.filter(pk=credentials.pk).exists()


def test_sidebar_links_bank_connections(signed_in):
    html = signed_in.get(reverse("plaid_connections")).content.decode()
    assert '<a href="/plaid/" aria-current="page">Bank connections</a>' in html
