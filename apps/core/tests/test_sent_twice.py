"""A form that arrives twice is acted on once (core.middleware.SentTwiceMiddleware)."""

import re
from urllib.parse import urlencode

import pytest
from django.urls import reverse

from apps.core.middleware import SENT_FORMS_KEPT, SENT_FORMS_KEY, SENT_TWICE
from apps.planning.models import Trip

pytestmark = pytest.mark.django_db

URL = "trip_create"


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


def fill_in(client, **changes):
    """The form's values with the token its page gave it, as a browser would send them."""
    html = client.get(reverse(URL)).content.decode()
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', html).group(1)
    return {
        "csrfmiddlewaretoken": token,
        "name": "Montreal",
        "start_date": "2026-12-26",
        "end_date": "2026-12-27",
        **changes,
    }


def send(client, data, url=None, **extra):
    return client.post(
        url or reverse(URL),
        urlencode(data),
        content_type="application/x-www-form-urlencoded",
        **extra,
    )


def test_the_same_form_sent_again_saves_once_and_goes_to_the_same_place(signed_in, alice):
    data = fill_in(signed_in)
    first = send(signed_in, data)
    again = send(signed_in, data)
    assert first.status_code == again.status_code == 302 and again.url == first.url
    assert Trip.objects.for_user(alice).count() == 1
    assert SENT_TWICE in signed_in.get(again.url).content.decode()


def test_the_same_answers_on_a_fresh_page_are_a_new_thing(signed_in, alice):
    send(signed_in, fill_in(signed_in))
    send(signed_in, fill_in(signed_in))
    assert Trip.objects.for_user(alice).count() == 2


def test_a_changed_answer_from_the_same_page_is_saved(signed_in, alice):
    data = fill_in(signed_in)
    send(signed_in, data)
    send(signed_in, {**data, "name": "Ottawa"})
    assert Trip.objects.for_user(alice).count() == 2


def test_a_form_with_a_mistake_can_be_sent_again(signed_in, alice):
    data = fill_in(signed_in, name="")
    assert send(signed_in, data).status_code == 200
    assert send(signed_in, data).status_code == 200
    assert signed_in.session.get(SENT_FORMS_KEY) is None


def test_htmx_and_script_requests_are_left_alone(signed_in, alice):
    data = fill_in(signed_in)
    for extra in ({"HTTP_HX_REQUEST": "true"}, {"HTTP_SEC_FETCH_MODE": "cors"}):
        send(signed_in, data, **extra)
    assert Trip.objects.for_user(alice).count() == 2
    assert signed_in.session.get(SENT_FORMS_KEY) is None


def test_only_a_few_are_remembered_and_nothing_typed_is(signed_in):
    data = fill_in(signed_in)
    for number in range(SENT_FORMS_KEPT + 3):
        send(signed_in, {**data, "name": f"Secret trip {number}"})
    kept = signed_in.session[SENT_FORMS_KEY]
    assert len(kept) == SENT_FORMS_KEPT
    assert "Secret" not in str(kept)


def test_a_delete_sent_again_ends_where_the_first_one_did(signed_in, alice):
    data = fill_in(signed_in)
    send(signed_in, data)
    url = reverse("trip_delete", args=[Trip.objects.for_user(alice).get().pk])
    token = {"csrfmiddlewaretoken": data["csrfmiddlewaretoken"]}
    first = send(signed_in, token, url)
    again = send(signed_in, token, url)
    assert first.status_code == again.status_code == 302 and again.url == first.url
    page = signed_in.get(again.url)
    assert page.status_code == 200
    assert SENT_TWICE in page.content.decode()


def test_an_answer_that_said_why_not_is_not_taken_as_done(signed_in):
    url = reverse("recurring_dismiss")
    data = {**fill_in(signed_in), "merchant_key": "nothing like it"}
    for _ in range(2):
        assert send(signed_in, data, url).status_code == 302
        page = signed_in.get(reverse("recurring")).content.decode()
        assert "on offer any more" in page and SENT_TWICE not in page


def test_being_asked_for_the_password_first_is_not_taken_as_done(signed_in):
    url = reverse("mfa_activate_totp")
    data = {**fill_in(signed_in), "code": "123456"}
    for _ in range(2):
        assert reverse("account_reauthenticate") in send(signed_in, data, url).url
    assert signed_in.session.get(SENT_FORMS_KEY) is None


def test_another_session_is_never_answered_from_this_one(signed_in, alice, client, bob):
    data = fill_in(signed_in)
    send(signed_in, data)
    client.logout()
    client.force_login(bob)
    send(client, data)
    assert Trip.objects.for_user(bob).count() == 1
