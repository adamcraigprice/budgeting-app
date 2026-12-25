"""A form that arrives twice is acted on once (core.middleware.SentTwiceMiddleware)."""

import re
import threading
from urllib.parse import urlencode

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test import Client
from django.urls import reverse

from apps.core import middleware
from apps.core.middleware import (
    SENT_FORMS_KEPT,
    SENT_FORMS_KEY,
    SENT_TWICE,
    STILL_BEING_SENT,
    SentTwiceMiddleware,
)
from apps.planning import views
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


# --- Both copies here at once (ISSUE-922) ---


@pytest.fixture
def during_the_wait(monkeypatch):
    """Runs what a test puts in `do` while a second copy waits for the first; lists the waits."""
    during = {"do": lambda: None, "waits": []}

    def sleep(seconds):
        during["waits"].append(seconds)
        if seconds:
            during["do"]()

    monkeypatch.setattr(middleware.time, "sleep", sleep)
    return during


@pytest.fixture
def during_the_save(monkeypatch):
    """Runs what a test puts in `do` inside the trip's own view, before it saves."""
    during = {"do": lambda: None}
    save = views.TripCreate.form_valid

    def form_valid(view, form):
        do, during["do"] = during["do"], lambda: None
        do()
        return save(view, form)

    monkeypatch.setattr(views.TripCreate, "form_valid", form_valid)
    return during


def another_tab(client):
    """A second client in the same session, for a request that comes in the middle of one."""
    tab = Client(raise_request_exception=False)
    tab.cookies["sessionid"] = client.cookies["sessionid"].value
    tab.cookies["csrftoken"] = client.cookies["csrftoken"].value
    return tab


def cut_off(monkeypatch, client, data):
    """Sends the form to a server that stops half-way, and gives the name it's still held under."""
    names = []

    def stop(self, request, key, claim):
        names.append(claim)
        raise RuntimeError("stopped")

    client.raise_request_exception = False
    with monkeypatch.context() as patch:
        patch.setattr(SentTwiceMiddleware, "act", stop)
        assert send(client, data).status_code == 500
    return names[0]


def test_a_copy_that_arrives_during_the_first_is_not_acted_on_or_called_saved(
    signed_in, alice, during_the_save, during_the_wait
):
    data = fill_in(signed_in)
    tab = another_tab(signed_in)
    page = reverse(URL)
    second = []

    def twin():
        second.append(send(tab, data, headers={"referer": f"http://testserver{page}?from=menu"}))
        second.append(tab.get(second[0].url).content.decode())

    during_the_save["do"] = twin
    assert send(signed_in, data).status_code == 302
    answer, html = second
    assert answer.status_code == 302 and answer.url == f"{page}?from=menu"
    assert STILL_BEING_SENT.replace("'", "&#x27;") in html and SENT_TWICE not in html
    assert sum(during_the_wait["waits"]) == middleware.TWIN_WAIT_SECONDS
    assert Trip.objects.for_user(alice).count() == 1


def test_a_copy_goes_where_the_first_went_once_that_finishes(
    signed_in, alice, monkeypatch, during_the_wait
):
    data = fill_in(signed_in)
    claim = cut_off(monkeypatch, signed_in, data)
    during_the_wait["do"] = lambda: cache.set(claim, "/planning/trips/")
    assert send(signed_in, data).url == "/planning/trips/"
    assert SENT_TWICE in signed_in.get("/planning/trips/").content.decode()
    assert not Trip.objects.for_user(alice).exists()  # this copy did nothing itself


def test_a_copy_is_acted_on_when_the_first_was_refused_meanwhile(
    signed_in, alice, monkeypatch, during_the_wait
):
    data = fill_in(signed_in)
    claim = cut_off(monkeypatch, signed_in, data)
    during_the_wait["do"] = lambda: cache.delete(claim)
    assert send(signed_in, data).status_code == 302
    assert Trip.objects.for_user(alice).count() == 1


def test_a_form_whose_page_failed_can_be_sent_again(
    signed_in, alice, during_the_save, during_the_wait
):
    def fail():
        raise RuntimeError("the database went away")

    data = fill_in(signed_in)
    signed_in.raise_request_exception = False
    during_the_save["do"] = fail
    assert send(signed_in, data).status_code == 500
    assert send(signed_in, data).status_code == 302
    assert Trip.objects.for_user(alice).count() == 1 and during_the_wait["waits"] == []


def test_a_form_cut_off_half_way_is_free_again_soon(signed_in, alice, monkeypatch, during_the_wait):
    monkeypatch.setattr(middleware, "CLAIM_SECONDS", 0.05)
    data = fill_in(signed_in)
    claim = cut_off(monkeypatch, signed_in, data)
    during_the_wait["do"] = lambda: threading.Event().wait(0.1)
    assert send(signed_in, data).status_code == 302
    assert Trip.objects.for_user(alice).count() == 1
    assert cache.get(claim) == reverse("trip_list")


def test_a_slower_request_saving_the_session_does_not_make_it_new(signed_in, alice):
    data = fill_in(signed_in)
    session = signed_in.session
    session.items()  # reads it now, as a request that started before the form was sent has
    first = send(signed_in, data)
    session.save()
    assert signed_in.session.get(SENT_FORMS_KEY) is None
    assert send(signed_in, data).url == first.url
    assert Trip.objects.for_user(alice).count() == 1


def test_in_the_database_cache_production_uses(signed_in, alice, settings):
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.db.DatabaseCache",
            "LOCATION": "django_cache",
        }
    }
    call_command("createcachetable")
    data = fill_in(signed_in)
    session = signed_in.session
    session.items()
    first = send(signed_in, data)
    session.save()
    assert signed_in.session.get(SENT_FORMS_KEY) is None
    assert send(signed_in, data).url == first.url
    assert Trip.objects.for_user(alice).count() == 1
    # Neither what was typed nor the session's key.
    with connection.cursor() as cursor:
        cursor.execute("SELECT cache_key FROM django_cache")
        names = str(cursor.fetchall())
    assert "sent_form:" in names
    assert "Montreal" not in names and signed_in.session.session_key not in names
