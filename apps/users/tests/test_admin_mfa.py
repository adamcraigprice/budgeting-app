"""Admin-only 2FA: staff sign in with a password alone and enter a code when they open the
admin, once per session; non-staff with 2FA on are still asked at sign-in. Pinned to allauth
65.20.1 internals (the login stage path and the session's authentication records)."""

import allauth
import pytest
from allauth.account.adapter import DefaultAccountAdapter
from allauth.account.authentication import get_authentication_records
from allauth.account.internal.flows.login import AUTHENTICATION_METHODS_SESSION_KEY
from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from allauth.mfa.stages import AuthenticateStage
from allauth.mfa.totp.internal.auth import TOTP, format_hotp_value, hotp_value
from django.contrib.messages import get_messages
from django.utils import timezone

from apps.users import admin as users_admin
from apps.users import mfa as users_mfa
from apps.users.adapters import (
    ALLAUTH_MFA_STAGE,
    STAFF_SKIP_MFA_STAGE,
    ApprovalAccountAdapter,
    StaffSkipAuthenticateStage,
)
from apps.users.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "a-long-test-passphrase-42"
SECRET = "JBSWY3DPEHPK3PXP"
CODE_PAGE = "/accounts/2fa/reauthenticate/"


def make_user(email="boss@example.com", staff=True, totp=True):
    user = User.objects.create_user(email, PASSWORD)
    EmailAddress.objects.create(user=user, email=email, verified=True, primary=True)
    User.objects.filter(pk=user.pk).update(is_staff=staff, is_superuser=staff)
    if totp:
        TOTP.activate(user, SECRET)
    return user


def login(client, email="boss@example.com"):
    return client.post("/accounts/login/", {"login": email, "password": PASSWORD})


def current_code():
    counter = int(timezone.now().timestamp()) // 30
    return format_hotp_value(hotp_value(SECRET, counter))


# allauth internals this relies on: an upgrade that changes them must fail here first.


def test_pinned_to_allauth_65_20_1():
    # On an upgrade: re-check the tests below and the gate in apps/users/admin.py, then bump this.
    assert allauth.__version__ == "65.20.1"


def test_allauth_login_stages_include_the_mfa_stage_we_replace():
    stages = DefaultAccountAdapter().get_login_stages()
    assert ALLAUTH_MFA_STAGE in stages
    ours = ApprovalAccountAdapter().get_login_stages()
    assert STAFF_SKIP_MFA_STAGE in ours and ALLAUTH_MFA_STAGE not in ours
    assert ours.index(STAFF_SKIP_MFA_STAGE) == stages.index(ALLAUTH_MFA_STAGE)
    assert StaffSkipAuthenticateStage.key == AuthenticateStage.key  # the trust stage looks it up
    assert callable(AuthenticateStage._should_handle)


def test_the_code_page_records_an_mfa_method_in_the_session(client):
    make_user()
    login(client)
    client.post(CODE_PAGE, {"code": current_code()})
    records = client.session[AUTHENTICATION_METHODS_SESSION_KEY]
    assert AUTHENTICATION_METHODS_SESSION_KEY == "account_authentication_methods"
    assert records[-1]["method"] == users_mfa.MFA_METHOD == "mfa"
    assert records[-1]["reauthenticated"] is True
    assert [r["method"] for r in records[:-1]] == ["password"]


def test_get_authentication_records_reads_the_session_key(rf):
    request = rf.get("/")
    request.session = {AUTHENTICATION_METHODS_SESSION_KEY: [{"method": "mfa"}]}
    assert get_authentication_records(request) == [{"method": "mfa"}]


# Sign-in.


def test_staff_with_totp_sign_in_without_a_code(client):
    make_user()
    response = login(client)
    assert response.status_code == 302 and response.url == "/"
    assert client.get("/").status_code == 200


def test_non_staff_with_totp_are_still_asked_at_sign_in(client):
    make_user("alice@example.com", staff=False)
    response = login(client, "alice@example.com")
    assert response.url == "/accounts/2fa/authenticate/"
    assert client.get("/").status_code == 302
    client.post("/accounts/2fa/authenticate/", {"code": current_code()})
    assert client.get("/").status_code == 200


# The admin gate.


def test_the_admin_asks_staff_for_a_code_and_comes_back(client):
    make_user()
    login(client)
    response = client.get("/admin/users/user/?q=boss")
    assert response.status_code == 302
    assert response.url == CODE_PAGE + "?next=%2Fadmin%2Fusers%2Fuser%2F%3Fq%3Dboss"
    assert client.get(response.url).status_code == 200  # the code page itself doesn't loop

    response = client.post(response.url, {"code": current_code()})
    assert response.status_code == 302 and response.url == "/admin/users/user/?q=boss"
    assert client.get("/admin/users/user/?q=boss").status_code == 200
    # The rest of the session needs no more codes.
    assert client.get("/admin/").status_code == 200
    assert client.get("/admin/users/invite/").status_code == 200


def test_a_wrong_code_is_refused(client):
    make_user()
    login(client)
    response = client.post(CODE_PAGE + "?next=/admin/", {"code": "000000"})
    assert response.status_code == 200  # the form again, with an error
    assert response.context["form"].errors
    assert client.get("/admin/").url.startswith(CODE_PAGE)


def test_a_new_session_asks_again(client):
    make_user()
    login(client)
    client.post(CODE_PAGE, {"code": current_code()})
    assert client.get("/admin/").status_code == 200

    client.post("/accounts/logout/")
    login(client)
    assert client.get("/admin/").url.startswith(CODE_PAGE)


def test_a_password_reauthentication_does_not_count(client):
    make_user()
    login(client)
    response = client.post("/accounts/reauthenticate/?next=/admin/", {"password": PASSWORD})
    assert response.status_code == 302
    records = client.session[AUTHENTICATION_METHODS_SESSION_KEY]
    assert records[-1] == {**records[-1], "method": "password", "reauthenticated": True}
    assert client.get("/admin/").url.startswith(CODE_PAGE)


def test_staff_without_an_authenticator_are_sent_to_set_one_up(client):
    make_user(totp=False)
    login(client)
    response = client.get("/admin/users/invite/")
    assert response.status_code == 302 and response.url == "/accounts/2fa/"
    assert users_admin.SETUP_MESSAGE in [str(m) for m in get_messages(response.wsgi_request)]
    assert users_admin.SETUP_MESSAGE in client.get("/accounts/2fa/").content.decode()


def test_admin_logout_works_without_a_code(client):
    make_user()
    login(client)
    client.post("/admin/logout/")
    assert client.get("/").status_code == 302  # signed out


def test_admin_login_page_sends_staff_to_the_code_page_not_a_loop(client):
    make_user()
    login(client)
    response = client.get("/admin/login/?next=/admin/", follow=True)
    assert response.redirect_chain[-1][0].startswith(CODE_PAGE)
    assert response.status_code == 200


def test_non_staff_are_kept_out_of_the_admin_as_before(client):
    make_user("alice@example.com", staff=False)
    login(client, "alice@example.com")
    client.post("/accounts/2fa/authenticate/", {"code": current_code()})
    assert client.get("/").status_code == 200
    response = client.get("/admin/")
    assert response.status_code == 302 and response.url.startswith("/admin/login/")
    assert client.get("/admin/login/").status_code == 403


def test_anonymous_visitors_go_to_the_sign_in_page(client):
    response = client.get("/admin/users/user/")
    assert response.status_code == 302 and response.url.startswith("/accounts/login/")


# Step-up: the account-security pages (users/mfa.py). A stolen staff password must not reach
# them, or it could read a recovery code, swap the TOTP or move the email, then open the admin.

STEP_UP_PAGES = [
    "/accounts/2fa/recovery-codes/",
    "/accounts/2fa/recovery-codes/generate/",
    "/accounts/2fa/recovery-codes/download/",
    "/accounts/2fa/totp/deactivate/",
    "/accounts/email/",
    "/accounts/password/change/",
]


def password_reauthenticate(client):
    client.post("/accounts/reauthenticate/", {"password": PASSWORD})


@pytest.mark.parametrize("path", STEP_UP_PAGES)
def test_a_password_alone_doesnt_reach_the_security_pages(client, path):
    make_user()
    login(client)
    password_reauthenticate(client)
    for response in (client.get(path), client.post(path, {})):
        assert response.status_code == 302, path
        assert response.url.startswith(CODE_PAGE + "?next="), path


def test_the_step_up_list_names_real_allauth_pages():
    from django.urls import reverse

    for name in users_mfa.STEP_UP_URL_NAMES:
        reverse(name)  # an allauth upgrade that renames one fails here


def test_the_reviewers_attack_path_is_closed(client):
    # Password -> password reauth -> recovery codes -> code page -> admin (found in review).
    from allauth.mfa.recovery_codes.internal.auth import RecoveryCodes

    user = make_user()
    codes = RecoveryCodes.activate(user).get_unused_codes()
    login(client)
    password_reauthenticate(client)
    page = client.get("/accounts/2fa/recovery-codes/")
    assert page.status_code == 302 and codes[0] not in page.content.decode()
    assert client.post("/accounts/2fa/totp/deactivate/", {}).status_code == 302
    assert Authenticator.objects.filter(user=user, type="totp").exists()
    assert client.get("/admin/").url.startswith(CODE_PAGE)


def test_after_a_code_the_security_pages_open(client):
    make_user()
    login(client)
    client.post(CODE_PAGE + "?next=/accounts/2fa/totp/deactivate/", {"code": current_code()})
    assert client.get("/accounts/2fa/totp/deactivate/").status_code == 200
    assert client.get("/accounts/email/").status_code == 200


def test_without_2fa_the_security_pages_work_as_before(client):
    make_user(totp=False)
    login(client)
    assert client.get("/accounts/email/").status_code == 200


def test_non_staff_with_2fa_reach_the_security_pages_with_their_sign_in_code(client):
    make_user("alice@example.com", staff=False)
    login(client, "alice@example.com")
    client.post("/accounts/2fa/authenticate/", {"code": current_code()})
    assert client.get("/accounts/email/").status_code == 200


def test_a_code_record_from_someone_elses_authenticator_doesnt_count(client):
    other = make_user("other@example.com", staff=False)
    make_user()
    login(client)
    session = client.session
    session[AUTHENTICATION_METHODS_SESSION_KEY] = session.get(
        AUTHENTICATION_METHODS_SESSION_KEY, []
    ) + [{"method": "mfa", "at": 0, "id": Authenticator.objects.get(user=other).pk}]
    session.save()
    assert client.get("/admin/").url.startswith(CODE_PAGE)
    assert client.get("/accounts/email/").url.startswith(CODE_PAGE)


def test_a_superuser_who_isnt_staff_is_asked_at_sign_in(client):
    user = make_user("root@example.com", staff=False)
    User.objects.filter(pk=user.pk).update(is_superuser=True)
    assert login(client, "root@example.com").url == "/accounts/2fa/authenticate/"


def test_the_setup_warning_isnt_added_on_background_admin_requests(client):
    make_user(totp=False)
    login(client)
    response = client.get("/admin/jsi18n/")
    assert response.status_code == 302
    assert users_admin.SETUP_MESSAGE not in [str(m) for m in get_messages(response.wsgi_request)]
