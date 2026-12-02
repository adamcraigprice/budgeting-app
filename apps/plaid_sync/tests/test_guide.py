"""The Plaid setup guide: a static page for signed-in users, linked from where keys are added."""

import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_guide_needs_a_sign_in(client):
    response = client.get(reverse("plaid_guide"))
    assert response.status_code == 302 and response.url.startswith("/accounts/login/")


def test_guide_covers_the_trial_plan_and_has_screenshot_placeholders(client, alice):
    client.force_login(alice)
    response = client.get(reverse("plaid_guide"))
    assert response.status_code == 200
    page = response.content.decode()
    # Trial plan notes (decisions.md, "Plaid Trial plan limits").
    for text in (
        "Trial plan",
        "10 bank links",
        "doesn't give the place back",
        "Reconnect, don't relink",
        "https://dashboard.plaid.com/trial-plan",
        "Don't use the paid Production request",
        "https://copiamoney.vercel.app",
        "Limited Production",
        "https://dashboard.plaid.com/activity/debugger",
        "don't disconnect and link the bank again",
        "Pay-as-you-go",
        "user_good",
    ):
        assert text in page, text
    assert page.count('class="screenshot-placeholder"') == 4
    for name, args in (
        ("plaid_credentials_create", ["sandbox"]),
        ("plaid_credentials_create", ["production"]),
        ("plaid_connections", []),
        ("import_upload", []),
        ("privacy", []),
    ):
        assert f'href="{reverse(name, args=args)}"' in page, name


def test_bank_connections_and_the_keys_form_link_the_guide(client, alice):
    client.force_login(alice)
    guide = f'href="{reverse("plaid_guide")}"'
    assert guide in client.get(reverse("plaid_connections")).content.decode()
    form = client.get(reverse("plaid_credentials_create", args=["sandbox"]))
    assert guide in form.content.decode()
