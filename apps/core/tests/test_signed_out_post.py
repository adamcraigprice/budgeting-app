"""A form sent after the session ended says so (core.middleware.SignInRequiredMiddleware)."""

from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse

from apps.core.middleware import SENT_WHILE_SIGNED_OUT

pytestmark = pytest.mark.django_db
PAGE = "/transactions/?q=coffee"


def next_of(response):
    url = urlsplit(response.url)
    assert url.path == reverse("account_login")
    return parse_qs(url.query)["next"]


def said(client, response):
    return SENT_WHILE_SIGNED_OUT.replace("'", "&#x27;") in client.get(response.url).content.decode()


def test_it_says_nothing_was_saved_and_comes_back_to_the_page(client):
    response = client.post(
        reverse("recurring_dismiss"),
        {"merchant_key": "x"},
        headers={"Referer": f"http://testserver{PAGE}"},
    )
    assert next_of(response) == [PAGE]
    assert said(client, response)


@pytest.mark.parametrize("referer", ["https://elsewhere.example/x", "", "javascript:alert(1)"])
def test_another_site_is_never_the_page_to_come_back_to(client, referer):
    response = client.post(reverse("trip_create"), headers={"Referer": referer})
    assert next_of(response) == [reverse("home")]


def test_opening_a_page_signed_out_says_nothing(client):
    response = client.get(PAGE)
    assert next_of(response) == [PAGE] and not said(client, response)


def test_a_scripts_request_leaves_no_message_behind(client):
    response = client.post(reverse("trip_create"), headers={"Sec-Fetch-Mode": "cors"})
    assert next_of(response) == [reverse("trip_create")] and not said(client, response)
