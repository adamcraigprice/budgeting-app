"""Account emails are branded HTML with a plain-text part, named for the app, not the host."""

import re

import pytest
from allauth.account.adapter import get_adapter
from allauth.core.context import request_context
from django.core import mail
from django.test import RequestFactory

from apps.users.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "a-long-test-passphrase-42"


def send(prefix, **context):
    request = RequestFactory().get("/")
    with request_context(request):
        get_adapter(request).send_mail(prefix, "alice@example.com", context)
    message = mail.outbox[-1]
    html = next(body for body, kind in message.alternatives if kind == "text/html")
    return message, html


def test_the_confirmation_email_is_branded_with_a_button_and_a_text_part():
    user = User.objects.create_user("alice@example.com", PASSWORD)
    url = "https://copia.example.com/accounts/confirm-email/abc:def/"
    message, html = send("account/email/email_confirmation", user=user, activate_url=url)

    assert message.subject == "Please Confirm Your Email Address"
    assert "Confirm your email address" in html and "Confirm email address</a>" in html
    assert f'href="{url}"' in html
    assert "Copia" in html
    assert url in message.body and "Copia" in message.body
    assert "Hello from" not in message.body + html
    assert "testserver" not in message.body + html


def test_the_confirmation_email_can_carry_a_code_instead_of_a_link():
    user = User.objects.create_user("alice@example.com", PASSWORD)
    message, html = send("account/email/email_confirmation", user=user, code="K7Q2ZP")
    assert "K7Q2ZP" in html and "K7Q2ZP" in message.body
    assert "Confirm email address</a>" not in html


def test_the_password_reset_email_has_a_button_and_the_link_in_text():
    url = "https://copia.example.com/accounts/password/reset/key/1-abc/"
    message, html = send("account/email/password_reset_key", password_reset_url=url)
    assert "Reset password</a>" in html and f'href="{url}"' in html
    assert url in message.body


@pytest.mark.parametrize(
    "prefix",
    [
        "account/email/password_changed",
        "account/email/email_changed",
        "mfa/email/totp_activated",
        "mfa/email/totp_deactivated",
        "mfa/email/recovery_codes_generated",
    ],
)
def test_security_notifications_are_branded_and_show_where_the_change_came_from(prefix):
    message, html = send(
        prefix,
        user=User.objects.create_user("alice@example.com", PASSWORD),
        ip="203.0.113.7",
        user_agent="Firefox",
        timestamp="Oct 30, 2026",
        from_email="a@example.com",
        to_email="b@example.com",
    )
    assert "Copia" in html and "203.0.113.7" in html and "Firefox" in html
    assert "203.0.113.7" in message.body


def test_the_html_has_no_unfilled_template_text():
    user = User.objects.create_user("alice@example.com", PASSWORD)
    _, html = send("account/email/email_confirmation", user=user, activate_url="https://x.test/c/")
    assert not re.search(r"\{\{|\{%", html)
