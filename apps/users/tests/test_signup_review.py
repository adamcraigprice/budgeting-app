"""Sign-up approval emails and the review page: every active superuser is emailed a signed,
7-day, single-use link once a pending sign-up confirms its address; only a POST decides;
approve opens the account, decline deletes it; the daily cron purges stale pending ones."""

import logging
import re
import time
from datetime import timedelta

import pytest
from allauth.account.models import EmailAddress
from allauth.core.context import request_context
from django.core import mail, signing
from django.core.cache import cache
from django.test import RequestFactory, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.core import cron
from apps.core.models import AuditEvent
from apps.core.timebudget import TimeBudget
from apps.transactions.models import Category
from apps.users import services
from apps.users.models import AccountDeletion, User

pytestmark = pytest.mark.django_db

PASSWORD = "a-long-test-passphrase-42"
EMAIL = "stranger@example.com"


@pytest.fixture(autouse=True)
def _fresh_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def admin_user():
    return User.objects.create_superuser("boss@example.com", PASSWORD)


def signup_and_confirm(client, email=EMAIL):
    client.post("/accounts/signup/", {"email": email, "password1": PASSWORD, "password2": PASSWORD})
    link = re.search(r"https?://[^\s\"<]+/accounts/confirm-email/[^\s\"<]+/", mail.outbox[-1].body)
    client.post("/" + link.group(0).split("/", 3)[3])
    return User.objects.get(email=email)


def review_path(message):
    url = re.search(r"https?://[^\s\"<]+/signup/review/[^\s\"<]+/", message.body).group(0)
    return "/" + url.split("/", 3)[3]


def html_of(message):
    return next(body for body, kind in message.alternatives if kind == "text/html")


def pending_user(email=EMAIL, **extra):
    return User.objects.create_user(email, PASSWORD, approval="pending", is_active=False, **extra)


def path_for(user, admin):
    return reverse("signup_review", args=[services.review_token(user, admin)])


def in_request(func, *args, **kwargs):
    request = RequestFactory().post("/")
    with request_context(request):
        return func(request, *args, **kwargs)


# --- The admin notice ---


def test_confirming_emails_every_active_superuser_a_review_link(client, admin_user):
    other = User.objects.create_superuser("second@example.com", PASSWORD)
    User.objects.create_superuser("gone@example.com", PASSWORD, is_active=False)
    User.objects.create_user("staff@example.com", PASSWORD, is_staff=True)
    signup_and_confirm(client)

    notices = [m for m in mail.outbox if m.subject == "New sign-up waiting for approval"]
    assert sorted(m.to[0] for m in notices) == [admin_user.email, other.email]
    message = notices[0]
    html = html_of(message)
    assert EMAIL in message.body and EMAIL in html
    assert "Review sign-up</a>" in html
    assert "Copia" in html and "testserver" not in message.body + html
    # Each admin's link is their own.
    assert review_path(notices[0]) != review_path(notices[1])


def test_no_notice_before_the_address_is_confirmed(client, admin_user):
    client.post("/accounts/signup/", {"email": EMAIL, "password1": PASSWORD, "password2": PASSWORD})
    assert [m.subject for m in mail.outbox] == ["Please Confirm Your Email Address"]


def test_an_invite_signup_notifies_nobody(client, admin_user):
    _, code = services.create_invite()
    client.get(f"/invite/{code}/")
    user = signup_and_confirm(client)
    assert user.approval == "approved" and EmailAddress.objects.get(user=user).verified
    assert not any("waiting for approval" in m.subject for m in mail.outbox)


def test_with_no_admin_the_notice_logs_a_warning(client, caplog):
    with caplog.at_level(logging.WARNING, logger="apps.users.services"):
        signup_and_confirm(client)
    assert "no admin could be emailed" in caplog.text
    assert EMAIL not in caplog.text


# --- The review page ---


def test_the_link_shows_the_signup_without_deciding_anything(client, admin_user):
    user = signup_and_confirm(client)
    client.logout()
    response = client.get(review_path(mail.outbox[-1]))
    assert response.status_code == 200
    assert EMAIL.encode() in response.content
    assert b'value="approve"' in response.content and b'value="decline"' in response.content
    assert "no-store" in response["Cache-Control"]
    user.refresh_from_db()
    assert user.approval == "pending" and not user.is_active


def test_approve_opens_the_account_audits_and_emails_a_sign_in_link(client, admin_user):
    user = signup_and_confirm(client)
    path = review_path(mail.outbox[-1])
    mail.outbox.clear()
    response = client.post(path, {"decision": "approve"})

    assert response.status_code == 200 and b"Sign-up approved" in response.content
    assert "no-store" in response["Cache-Control"]
    user.refresh_from_db()
    assert user.approval == "approved" and user.is_active
    assert user.approval_decided_by == admin_user
    assert user.approval_decided_at is not None
    event = AuditEvent.objects.get(user=user, action="approve_signup")
    assert event.actor_type == "system"
    assert event.changes["approval"] == {"old": "pending", "new": "approved"}
    assert event.changes["approval_decided_by"]["new"] == str(admin_user.pk)

    [message] = mail.outbox
    assert message.to == [EMAIL] and message.subject == "Your account is ready"
    assert "/accounts/login/" in message.body and "Sign in</a>" in html_of(message)
    # The person can now sign in.
    assert client.post("/accounts/login/", {"login": EMAIL, "password": PASSWORD}).url == "/"


def test_decline_deletes_the_account_and_tells_the_person(client, admin_user):
    user = signup_and_confirm(client)
    assert Category.objects.filter(user=user).exists()  # default categories made at sign-up
    path = review_path(mail.outbox[-1])
    mail.outbox.clear()
    response = client.post(path, {"decision": "decline"})

    assert response.status_code == 200 and b"Sign-up declined" in response.content
    assert not User.objects.filter(email=EMAIL).exists()
    assert not EmailAddress.objects.filter(email=EMAIL).exists()
    assert not Category.objects.filter(user_id=user.pk).exists()
    assert AccountDeletion.objects.count() == 1
    [message] = mail.outbox
    assert message.to == [EMAIL] and message.subject == "Your sign-up wasn't approved"
    assert "deleted" in message.body


def test_a_decided_link_stops_working_and_says_only_that(client, admin_user):
    user = signup_and_confirm(client)
    path = review_path(mail.outbox[-1])
    client.post(path, {"decision": "approve"})

    again = client.get(path)
    assert again.status_code == 200 and b"already approved" in again.content
    assert EMAIL.encode() not in again.content
    client.post(path, {"decision": "decline"})
    assert User.objects.get(pk=user.pk).is_active


def test_a_declined_link_says_no_longer_waiting(client, admin_user):
    signup_and_confirm(client)
    path = review_path(mail.outbox[-1])
    client.post(path, {"decision": "decline"})
    again = client.post(path, {"decision": "approve"})
    assert b"no longer waiting" in again.content and EMAIL.encode() not in again.content
    assert not User.objects.filter(email=EMAIL).exists()


def test_a_second_admins_link_also_stops_working(client, admin_user):
    other = User.objects.create_superuser("second@example.com", PASSWORD)
    user = pending_user()
    first, second = path_for(user, admin_user), path_for(user, other)
    client.post(first, {"decision": "approve"})
    response = client.post(second, {"decision": "decline"})
    assert b"already approved" in response.content
    assert User.objects.get(pk=user.pk).approval_decided_by == admin_user


@pytest.mark.parametrize("token", ["nonsense", "a:b:c", "eyJ1IjoiMSJ9:1abc:xyz"])
def test_a_bad_link_is_a_plain_404(client, token):
    response = client.get(f"/signup/review/{token}/")
    assert response.status_code == 404
    assert b"We can't find that page" in response.content


def test_an_expired_link_is_a_plain_404(client, admin_user, monkeypatch):
    user = pending_user()
    eight_days_ago = time.time() - timedelta(days=8).total_seconds()
    monkeypatch.setattr(signing.time, "time", lambda: eight_days_ago)
    path = path_for(user, admin_user)
    monkeypatch.undo()
    assert client.get(path).status_code == 404
    assert client.post(path, {"decision": "approve"}).status_code == 404
    assert User.objects.get(pk=user.pk).is_pending_approval


def test_a_link_from_another_signer_is_refused(client, admin_user):
    user = pending_user()
    token = signing.TimestampSigner(salt="something-else").sign_object(
        {"u": str(user.pk), "a": "pending", "r": str(admin_user.pk)}
    )
    assert client.get(f"/signup/review/{token}/").status_code == 404


def test_an_unknown_decision_changes_nothing(client, admin_user):
    user = pending_user()
    response = client.post(path_for(user, admin_user), {"decision": "maybe"})
    assert response.status_code == 400
    assert User.objects.get(pk=user.pk).is_pending_approval


def test_the_review_page_is_rate_limited_per_ip(client, admin_user):
    user = pending_user()
    path = path_for(user, admin_user)
    with override_settings(ACCOUNT_RATE_LIMITS={"signup_review": "2/m/ip"}):
        assert client.get(path).status_code == 200
        assert client.get("/signup/review/bad/").status_code == 404
        refused = client.post(path, {"decision": "approve"})
    assert refused.status_code == 429
    assert User.objects.get(pk=user.pk).is_pending_approval


def test_the_review_rate_is_set(settings):
    assert settings.ACCOUNT_RATE_LIMITS["signup_review"] == "20/m/ip,100/h/ip"


def test_a_signed_in_user_sees_the_same_page(client, alice, admin_user):
    user = pending_user()
    client.force_login(alice)
    response = client.get(path_for(user, admin_user))
    assert response.status_code == 200 and EMAIL.encode() in response.content


# --- The services ---


def test_only_one_decision_wins(admin_user):
    user = pending_user()
    assert in_request(services.approve_signup, user.pk, admin_id=admin_user.pk) is not None
    assert in_request(services.approve_signup, user.pk, admin_id=admin_user.pk) is None
    assert in_request(services.decline_signup, user.pk) is None
    assert AuditEvent.objects.filter(action="approve_signup").count() == 1
    assert User.objects.get(pk=user.pk).is_active


def test_decline_after_decline_does_nothing(admin_user):
    user = pending_user()
    assert in_request(services.decline_signup, user.pk) is not None
    assert in_request(services.decline_signup, user.pk) is None
    assert AccountDeletion.objects.count() == 1


def test_an_approved_user_cannot_be_declined(alice):
    assert in_request(services.decline_signup, alice.pk) is None
    assert User.objects.filter(pk=alice.pk).exists()


@pytest.mark.parametrize(
    "demotion", [{"is_superuser": False}, {"is_staff": False}, {"is_active": False}]
)
def test_a_link_sent_to_someone_no_longer_a_reviewer_is_dead(client, admin_user, demotion):
    user = pending_user()
    path = path_for(user, admin_user)
    User.objects.filter(pk=admin_user.pk).update(**demotion)
    assert client.get(path).status_code == 404
    assert client.post(path, {"decision": "approve"}).status_code == 404
    assert client.post(path, {"decision": "decline"}).status_code == 404
    user.refresh_from_db()
    assert user.approval == "pending" and not user.is_active


def test_a_superuser_who_isnt_staff_is_not_a_reviewer(admin_user):
    other = User.objects.create_superuser("root2@example.com", PASSWORD)
    User.objects.filter(pk=other.pk).update(is_staff=False)
    assert list(services.review_admins()) == [admin_user]


def test_the_decisions_need_a_csrf_token(admin_user):
    from django.test import Client

    user = pending_user()
    strict = Client(enforce_csrf_checks=True)
    path = path_for(user, admin_user)
    assert strict.get(path).status_code == 200
    assert strict.post(path, {"decision": "approve"}).status_code == 403
    assert strict.post(path, {"decision": "decline"}).status_code == 403
    user.refresh_from_db()
    assert user.approval == "pending"


def test_a_failing_mail_server_doesnt_undo_the_approval(admin_user, monkeypatch, caplog):
    user = pending_user()

    def broken(*args, **kwargs):
        raise OSError(f"SMTP refused {EMAIL}")

    monkeypatch.setattr("allauth.account.adapter.DefaultAccountAdapter.send_mail", broken)
    with caplog.at_level(logging.ERROR, logger="apps.users.services"):
        approved = in_request(services.approve_signup, user.pk, admin_id=admin_user.pk)
    assert approved.is_active
    assert "signup_approved" in caplog.text and EMAIL not in caplog.text


def test_the_token_carries_the_approval_value(admin_user):
    user = pending_user()
    user_id, approval, admin_id = services.read_review_token(
        services.review_token(user, admin_user)
    )
    assert (user_id, approval, admin_id) == (str(user.pk), "pending", str(admin_user.pk))


# --- The daily purge ---


def test_the_cron_purges_pending_accounts_after_14_days(admin_user):
    now = timezone.now()
    old = pending_user("old@example.com", date_joined=now - timedelta(days=15))
    recent = pending_user("recent@example.com", date_joined=now - timedelta(days=13))
    approved_old = User.objects.create_user("fine@example.com", PASSWORD)
    User.objects.filter(pk=approved_old.pk).update(date_joined=now - timedelta(days=60))
    assert Category.objects.filter(user=old).exists()

    assert services.purge_stale_pending(TimeBudget(60)) == 1
    assert not User.objects.filter(pk=old.pk).exists()
    assert not Category.objects.filter(user_id=old.pk).exists()
    assert User.objects.filter(pk__in=[recent.pk, approved_old.pk, admin_user.pk]).count() == 3
    assert AccountDeletion.objects.count() == 1
    assert len(mail.outbox) == 0


def test_the_purge_leaves_pending_rows_that_are_active_staff_or_own_plaid_data(admin_user, caplog):
    from tests.test_cross_user_access import make_plaid_credentials

    old = timezone.now() - timedelta(days=20)
    active = pending_user("active@example.com", date_joined=old)
    User.objects.filter(pk=active.pk).update(is_active=True)
    staff = pending_user("staff@example.com", date_joined=old, is_staff=True)
    plaid = pending_user("plaid@example.com", date_joined=old)
    make_plaid_credentials(plaid)
    plain = pending_user("plain@example.com", date_joined=old)
    with caplog.at_level(logging.WARNING, logger="apps.users.services"):
        assert services.purge_stale_pending(TimeBudget(60)) == 1
    assert not User.objects.filter(pk=plain.pk).exists()
    assert User.objects.filter(pk__in=[active.pk, staff.pk, plaid.pk]).count() == 3
    assert "Left 3 stale pending sign-ups" in caplog.text
    assert "@example.com" not in caplog.text


def test_the_purge_deletes_at_most_50_a_run(admin_user, monkeypatch):
    assert services.PENDING_PURGE_PER_RUN == 50
    monkeypatch.setattr(services, "PENDING_PURGE_PER_RUN", 2)
    old = timezone.now() - timedelta(days=20)
    for n in range(3):
        pending_user(f"p{n}@example.com", date_joined=old)
    assert services.purge_stale_pending(TimeBudget(60)) == 2
    assert services.purge_stale_pending(TimeBudget(60)) == 1


def test_the_purge_stops_when_the_time_budget_runs_out(admin_user):
    pending_user(date_joined=timezone.now() - timedelta(days=20))
    assert services.purge_stale_pending(TimeBudget(0)) == 0
    assert User.objects.filter(email=EMAIL).exists()


def test_the_purge_warns_when_nobody_can_review(caplog):
    pending_user()
    with caplog.at_level(logging.WARNING, logger="apps.users.services"):
        services.purge_stale_pending(TimeBudget(60))
    assert "no active superuser has an email" in caplog.text


def test_the_purge_is_quiet_with_a_reviewer(admin_user, caplog):
    pending_user()
    with caplog.at_level(logging.WARNING, logger="apps.users.services"):
        services.purge_stale_pending(TimeBudget(60))
    assert "no active superuser" not in caplog.text


def test_the_purge_job_runs_once_per_run_outside_a_transaction():
    job = cron.global_jobs()["purge_stale_pending"]
    assert job.cron_atomic is False


def test_the_daily_run_purges_stale_pending(admin_user):
    pending_user(date_joined=timezone.now() - timedelta(days=15))
    result = cron.run_daily(
        TimeBudget(60),
        registered={},
        registered_global={"purge_stale_pending": cron.global_jobs()["purge_stale_pending"]},
    )
    assert result.failures == []
    assert not User.objects.filter(email=EMAIL).exists()
