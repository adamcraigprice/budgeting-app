"""allauth's pages in the app's own words: every step of a password reset and of 2FA has a way
on, and the forms check what allauth checks."""

import re

import pytest
from allauth.account.models import EmailAddress
from allauth.mfa.totp.internal.auth import TOTP, format_hotp_value, hotp_value
from django.conf import settings
from django.core import mail
from django.utils import timezone

from apps.users.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "a-long-test-passphrase-42"
NEW = "another-long-passphrase-43"
EMAIL = "alice@example.com"


@pytest.fixture
def user():
    user = User.objects.create_user(EMAIL, PASSWORD)
    EmailAddress.objects.create(user=user, email=EMAIL, verified=True, primary=True)
    return user


def main(response):
    return response.content.decode().split("<main", 1)[1].split("</main>", 1)[0]


def totp(secret):
    return format_hotp_value(hotp_value(secret, int(timezone.now().timestamp()) // 30))


def reset_link(client):
    client.post("/accounts/password/reset/", {"email": EMAIL})
    return re.search(r"/accounts/password/reset/key/[^\s\"<]+/", mail.outbox[-1].body).group(0)


def test_a_password_reset_ends_with_a_sign_in_button(client, user):
    form = client.get(reset_link(client), follow=True)
    assert "Choose a new password" in main(form)
    data = {"password1": NEW, "password2": NEW}
    done = client.post(form.redirect_chain[-1][0], data, follow=True)
    assert "Your password is changed" in main(done)
    assert 'class="button primary" href="/accounts/login/"' in main(done)
    assert main(done).count("changed") == 1  # not said twice
    user.refresh_from_db()
    assert user.check_password(NEW)


def test_a_used_reset_link_says_so_and_offers_both_ways_on(client, user):
    link = reset_link(client)
    user.set_password(NEW)
    user.save()
    page = main(client.get(link, follow=True))
    assert "This link no longer works" in page and "Token" not in page
    assert 'href="/accounts/login/"' in page and 'href="/accounts/password/reset/"' in page


def test_no_account_page_says_contact_us(client, user):
    pages = ["login/", "signup/", "password/reset/", "password/reset/done/", "confirm-email/"]
    for path in [*pages, "password/reset/key/1-abc/", "inactive/"]:
        page = main(client.get(f"/accounts/{path}"))
        assert "contact us" not in page.lower(), path


def test_the_password_rules_line_matches_the_validators(client, user):
    from apps.users.forms import PASSWORD_RULES

    names = {rule["NAME"].rsplit(".", 1)[1] for rule in settings.AUTH_PASSWORD_VALIDATORS}
    assert names == {
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    }
    assert not any("OPTIONS" in rule for rule in settings.AUTH_PASSWORD_VALIDATORS)  # length 8
    client.force_login(user, backend="apps.users.backends.ApprovalAuthenticationBackend")
    assert PASSWORD_RULES in main(client.get("/accounts/password/change/"))
    data = {"oldpassword": PASSWORD, "password1": "12345678", "password2": "12345678"}
    assert "entirely numeric" in main(client.post("/accounts/password/change/", data))
    user.refresh_from_db()
    assert user.check_password(PASSWORD)


def test_changing_the_password_goes_back_to_settings_and_says_so(client, user):
    client.force_login(user, backend="apps.users.backends.ApprovalAuthenticationBackend")
    data = {"oldpassword": PASSWORD, "password1": NEW, "password2": NEW}
    response = client.post("/accounts/password/change/", data, follow=True)
    assert response.redirect_chain[-1][0] == "/settings/"
    assert "Your password is changed." in main(response)


def test_the_two_factor_pages_from_set_up_to_off(client, user):
    client.post("/accounts/login/", {"login": EMAIL, "password": PASSWORD})
    assert "Set it up" in main(client.get("/accounts/2fa/"))
    asked = client.get("/accounts/2fa/totp/activate/", follow=True)
    assert "Enter your password to go on" in main(asked)
    page = main(client.post(asked.redirect_chain[-1][0], {"password": PASSWORD}, follow=True))
    secret = re.search(r"<code>([A-Z2-7]+)</code>", page).group(1)
    assert 'class="qr"' in page
    codes = client.post("/accounts/2fa/totp/activate/", {"code": totp(secret)}, follow=True)
    # The recovery codes ask for a code first (users/mfa.py), and offer no password instead.
    assert "Confirm it&#x27;s you" in main(codes) or "Confirm it's you" in main(codes)
    assert "Use your password" not in main(codes)
    codes = client.post(codes.redirect_chain[-1][0], {"code": totp(secret)}, follow=True)
    assert "Recovery codes" in main(codes) and "10 of 10 are left" in main(codes)
    assert "Turn off" in main(client.get("/accounts/2fa/"))
    off = client.post("/accounts/2fa/totp/deactivate/", follow=True)
    assert "Two-factor authentication is off." in main(off)


def test_signing_in_with_a_code_can_be_cancelled(client, user):
    TOTP.activate(user, "JBSWY3DPEHPK3PXP")
    response = client.post("/accounts/login/", {"login": EMAIL, "password": PASSWORD}, follow=True)
    assert "Enter your code" in main(response)
    response = client.post("/accounts/logout/", {"next": "/accounts/login/"}, follow=True)
    assert "<h1>Sign in</h1>" in main(response)
