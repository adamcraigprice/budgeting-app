"""The email confirmation pages: sending the email again (the same for an address that already
has an account), a link opened in another browser, and links that are used up or expired."""

import re
import time
from types import SimpleNamespace

import pytest
from allauth.account.models import EmailAddress
from django.core import mail
from django.core.cache import cache
from django.test import Client

from apps.users.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "a-long-test-passphrase-42"
EMAIL = "stranger@example.com"
SENT = "/accounts/confirm-email/"


def signup(client, email=EMAIL):
    data = {"email": email, "password1": PASSWORD, "password2": PASSWORD}
    return client.post("/accounts/signup/", data)


def confirm_path():
    return re.search(r"/accounts/confirm-email/[^\s\"<]+/", mail.outbox[-1].body).group(0)


def text(response):
    main = response.content.decode().split("<main", 1)[1].split("</main>", 1)[0]
    main = re.sub(r'value="[^"]*"', "", main)  # the CSRF token
    return " ".join(re.sub(r"<[^>]+>", " ", main.split(">", 1)[1]).split())


def test_confirming_in_another_browser_lands_on_the_waiting_page(client):
    signup(client)
    response = Client().post(confirm_path())
    assert response.status_code == 302 and response.url == "/signup/pending/"
    assert EmailAddress.objects.get().verified


def test_an_approved_account_confirming_elsewhere_goes_to_sign_in(client):
    signup(client)
    User.objects.update(approval="approved", is_active=True)
    other = Client()
    response = other.post(confirm_path())
    assert response.status_code == 302 and response.url == "/accounts/login/"
    assert "_auth_user_id" not in other.session


def test_the_sent_page_names_the_address_and_sends_again(client):
    signup(client)
    page = text(client.get(SENT))
    assert f"We sent a link to {EMAIL}" in page and "approves your account by hand" in page
    assert "Send it again" in page
    cache.clear()  # the 3 minutes between two emails to one address
    response = client.post(SENT, follow=True)
    assert f"Sent again to {EMAIL}." in text(response)
    assert len(mail.outbox) == 2 and "confirm-email" in mail.outbox[-1].body


def test_sending_again_within_three_minutes_says_to_wait(client):
    signup(client)
    response = client.post(SENT, follow=True)
    assert "less than 3 minutes ago" in text(response)
    assert len(mail.outbox) == 1


def test_an_address_with_an_account_looks_no_different(client):
    User.objects.create_user("taken@example.com", PASSWORD)
    pages = []
    for email in ["Taken@example.com", "Brand-New@example.com"]:
        browser = Client()
        signup(browser, email)
        seen = [text(browser.get(SENT)), text(browser.post(SENT, follow=True))]
        cache.clear()
        seen.append(text(browser.post(SENT, follow=True)))
        pages.append([page.replace(email.lower(), "ADDRESS") for page in seen])
    assert pages[0] == pages[1]
    assert "ADDRESS" in pages[0][0]
    bodies = [message.body for message in mail.outbox if message.to == ["taken@example.com"]]
    assert len(bodies) == 2 and not any("confirm-email" in body for body in bodies)


def test_sending_again_without_a_sign_up_asks_to_sign_in(client):
    page = text(client.get(SENT))
    assert "We sent you a link" in page
    response = client.post(SENT, follow=True)
    assert response.redirect_chain[-1][0] == "/accounts/login/"
    assert "Sign in with your email and password" in text(response)
    assert not mail.outbox


def test_sending_again_once_confirmed_elsewhere_says_so(client):
    signup(client)
    Client().post(confirm_path())
    mail.outbox.clear()
    cache.clear()
    response = client.post(SENT, follow=True)
    assert "already confirmed" in text(response)
    assert not mail.outbox


def test_a_used_link_says_its_confirmed_and_what_happens_next(client):
    signup(client)
    path = confirm_path()
    client.post(path)
    for response in [Client().get(path), Client().post(path)]:  # opened, or pressed, twice
        page = text(response)
        assert response.status_code == 200
        assert "Your email is already confirmed" in page and "approves each new account" in page
    User.objects.update(approval="approved", is_active=True)
    page = text(Client().get(path))
    assert "Your email is already confirmed" in page and "approves" not in page


def test_an_expired_link_and_a_cut_short_one_say_how_to_get_a_new_one(client, monkeypatch):
    signup(client)
    path = confirm_path()
    later = SimpleNamespace(time=lambda: time.time() + 4 * 24 * 3600)
    with monkeypatch.context() as patch:
        patch.setattr("django.core.signing.time", later)
        page = text(Client().get(path))
    assert "This link has expired" in page and "work for 3 days" in page
    page = text(Client().get(path[:-6] + "/"))
    assert "This link doesn't work" in page and "Sign in" in page
    assert EMAIL not in page
