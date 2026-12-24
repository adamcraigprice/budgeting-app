"""The hardening pass: rate limits on the cron, the Plaid webhook, uploads and exports
(core/ratelimit.py), the error pages, the no-store header and production's log format."""

import logging

import pytest
from django.core.exceptions import PermissionDenied, SuspiciousOperation
from django.test import Client, RequestFactory, override_settings
from django.urls import reverse

from apps.core import cron, logs, ratelimit
from apps.core.models import AuditEvent
from apps.users import views as user_views

pytestmark = pytest.mark.django_db

SECRET = "cron-test-secret-0123456789abcdef"


def limits(**rates):
    return override_settings(ACCOUNT_RATE_LIMITS=rates)


# --- core.ratelimit ---


def test_allow_counts_gets_per_address():
    factory = RequestFactory()
    with limits(thing="2/m/ip"):
        hits = [ratelimit.allow(factory.get("/", REMOTE_ADDR="10.0.0.1"), "thing") for _ in "123"]
        other = ratelimit.allow(factory.get("/", REMOTE_ADDR="10.0.0.2"), "thing")
    assert hits == [True, True, False]
    assert other is True


def test_allow_counts_per_user_and_per_key(alice, bob):
    request = RequestFactory().post("/")
    with limits(thing="1/m/user", other="1/m/key"):
        assert ratelimit.allow(request, "thing", user=alice)
        assert not ratelimit.allow(request, "thing", user=alice)
        assert ratelimit.allow(request, "thing", user=bob)
        assert ratelimit.allow(request, "other", key="a")
        assert not ratelimit.allow(request, "other", key="a")


def test_an_action_without_a_rate_is_never_limited():
    request = RequestFactory().get("/")
    with limits():
        assert all(ratelimit.allow(request, "nothing") for _ in range(5))


def test_the_limits_this_pass_added_are_set(settings):
    assert settings.ACCOUNT_RATE_LIMITS["import_upload"] == "60/m/user,300/h/user"
    assert settings.ACCOUNT_RATE_LIMITS["data_export"] == "10/h/user"
    assert settings.ACCOUNT_RATE_LIMITS["plaid_webhook"] == "120/m/ip"
    assert settings.ACCOUNT_RATE_LIMITS["cron_run"] == "6/h/key"
    # The earlier ones are untouched.
    assert settings.ACCOUNT_RATE_LIMITS["login_failed"] == "10/m/ip"
    assert settings.ACCOUNT_RATE_LIMITS["delete_account"] == "5/15m/user"


# --- cron ---


@pytest.fixture
def runs(monkeypatch):
    seen = []
    monkeypatch.setattr(cron, "_JOBS", {"record": lambda user, budget: seen.append(user.pk)})
    monkeypatch.setattr(cron, "_GLOBAL_JOBS", {})
    return seen


def get_cron(client, token=SECRET):
    return client.get(reverse("cron_daily"), headers={"Authorization": f"Bearer {token}"})


@override_settings(CRON_SECRET=SECRET)
def test_cron_runs_are_limited_and_the_extra_run_does_nothing(client, alice, runs):
    with limits(cron_run="2/h/key"):
        statuses = [get_cron(client).status_code for _ in range(3)]
    assert statuses == [200, 200, 429]
    assert len(runs) == 2


@override_settings(CRON_SECRET=SECRET)
def test_requests_without_the_secret_never_use_up_the_cron_limit(client, alice, runs):
    with limits(cron_run="1/h/key"):
        rejected = [get_cron(client, "wrong-secret-of-enough-length").status_code for _ in "123"]
        accepted = get_cron(client)
        limited = get_cron(client)
    assert rejected == [401, 401, 401]
    assert accepted.status_code == 200
    assert limited.status_code == 429 and limited.content == b""


# --- Plaid webhook ---


def test_webhooks_are_limited_per_address_before_anything_is_read(client, monkeypatch):
    read = []
    monkeypatch.setattr(
        "apps.plaid_sync.webhooks.receive", lambda body, token: read.append(body) and None
    )
    url = reverse("plaid_webhook")
    with limits(plaid_webhook="2/m/ip"):
        statuses = [
            client.post(url, b"{}", content_type="application/json").status_code for _ in "123"
        ]
        elsewhere = client.post(url, b"{}", content_type="application/json", REMOTE_ADDR="10.9.9.9")
    assert statuses == [200, 200, 429]
    assert elsewhere.status_code == 200
    assert len(read) == 3


# --- uploads and exports ---


def test_uploads_are_limited_per_user(client, alice, bob, monkeypatch):
    client.force_login(alice)
    with limits(import_upload="1/m/user"):
        first = client.post(reverse("import_upload_file"), {})
        second = client.post(reverse("import_upload_file"), {})
        page = client.post(reverse("import_upload"), {})
        other = Client()
        other.force_login(bob)
        bobs = other.post(reverse("import_upload_file"), {})
    assert first.status_code == 400  # counted, then refused for having no file
    assert second.status_code == 429
    assert second.json() == {
        "errors": ["That's a lot of files at once. Wait a minute, then upload the rest."]
    }
    assert page.status_code == 429 and b"Slow down a little" in page.content
    assert bobs.status_code == 400


def test_the_upload_page_itself_is_never_limited(client, alice):
    client.force_login(alice)
    with limits(import_upload="1/m/user"):
        assert [client.get(reverse("import_upload")).status_code for _ in "123"] == [200] * 3


def test_exports_are_limited_per_user_and_a_refused_one_is_not_audited(client, alice):
    client.force_login(alice)
    with limits(data_export="1/h/user"):
        first = client.post(reverse("data_export"))
        b"".join(first.streaming_content)
        audited = AuditEvent.objects.for_user(alice).count()
        second = client.post(reverse("data_export"), follow=True)
    assert first.status_code == 200 and first["Content-Type"] == "application/zip"
    assert second.redirect_chain == [(reverse("your_data"), 302)]
    assert b"several times this hour" in second.content
    assert AuditEvent.objects.for_user(alice).count() == audited


# --- error pages ---


def assert_hardened(response):
    assert "script-src 'self'" in response["Content-Security-Policy"]
    assert "no-store" in response["Cache-Control"]
    assert "camera=()" in response["Permissions-Policy"]


def test_404_signed_out_and_signed_in(client, alice):
    signed_out = client.get("/no-such-page/")
    assert signed_out.status_code == 404
    assert b"We can't find that page" in signed_out.content
    assert b"Sign in" in signed_out.content and b"sidebar" not in signed_out.content
    assert_hardened(signed_out)
    client.force_login(alice)
    signed_in = client.get("/no-such-page/")
    assert signed_in.status_code == 404
    assert b"Back to Home" in signed_in.content and b"sidebar" in signed_in.content


def test_csrf_failure_page(alice):
    client = Client(enforce_csrf_checks=True)
    client.force_login(alice)
    response = client.post(reverse("set_theme"), {"theme": "dark"})
    assert response.status_code == 403
    assert b"That form has expired" in response.content
    assert b"data-go-back" in response.content  # static/js/forms.js
    assert_hardened(response)


@pytest.mark.parametrize(
    ("error", "status", "text"),
    [
        (PermissionDenied("secret reason"), 403, b"You can't open that page"),
        (SuspiciousOperation("secret reason"), 400, b"That request didn't make sense"),
    ],
)
def test_403_and_400_pages_never_say_why(client, monkeypatch, error, status, text):
    def fail(self, **kwargs):
        raise error

    monkeypatch.setattr(user_views.PrivacyNote, "get_context_data", fail)
    response = client.get(reverse("privacy"))
    assert response.status_code == status
    assert text in response.content and b"secret reason" not in response.content
    assert_hardened(response)


def test_500_page_stands_alone_and_shows_nothing_about_the_error(client, monkeypatch):
    def fail(self, **kwargs):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(user_views.PrivacyNote, "get_context_data", fail)
    client.raise_request_exception = False
    client.cookies["theme"] = "dark"
    response = client.get(reverse("privacy"))
    assert response.status_code == 500
    assert b"Something went wrong" in response.content
    assert b'data-theme="dark"' in response.content
    assert b"secret detail" not in response.content and b"RuntimeError" not in response.content
    assert b"<script" not in response.content
    assert_hardened(response)


def test_429_page(rf):
    request = rf.get("/")
    request.user = type("Anonymous", (), {"is_authenticated": False})()
    response = ratelimit.too_many(request)
    assert response.status_code == 429 and b"Slow down a little" in response.content


# --- headers ---


def test_pages_are_never_stored_and_a_view_can_still_set_its_own(client, alice):
    assert "no-store" in client.get(reverse("account_login"))["Cache-Control"]
    client.force_login(alice)
    assert "no-store" in client.get(reverse("home"))["Cache-Control"]
    assert "no-store" in client.get(reverse("chart_category_breakdown"))["Cache-Control"]
    export = client.post(reverse("data_export"))
    assert export["Cache-Control"] == "no-store"


def test_permissions_policy_everywhere_but_the_plaid_link_pages(client, alice):
    from apps.core.middleware import PERMISSIONS_POLICY
    from apps.plaid_sync.tests.conftest import make_credentials, make_item

    assert client.get(reverse("account_login"))["Permissions-Policy"] == PERMISSIONS_POLICY
    assert client.get(reverse("privacy"))["Permissions-Policy"] == PERMISSIONS_POLICY
    for feature in ("camera", "microphone", "geolocation", "payment", "usb"):
        assert f"{feature}=()" in PERMISSIONS_POLICY
    client.force_login(alice)
    credentials = make_credentials(alice)
    item = make_item(credentials)
    for name in ("home", "plaid_connections", "chart_category_breakdown", "settings"):
        assert client.get(reverse(name))["Permissions-Policy"] == PERMISSIONS_POLICY, name
    # Plaid's own iframe runs on these two, so they carry no policy.
    link = client.get(reverse("plaid_link", args=[credentials.pk]))
    reconnect = client.get(reverse("plaid_reconnect", args=[item.pk]))
    assert link.status_code == 200 and reconnect.status_code == 200
    assert "Permissions-Policy" not in link and "Permissions-Policy" not in reconnect


def test_static_files_are_answered_before_the_no_store_middleware(settings):
    # WhiteNoise answers a static file itself, so the middleware after it never sees one.
    order = settings.MIDDLEWARE
    assert order.index("apps.core.middleware.NoStoreMiddleware") == (
        order.index("whitenoise.middleware.WhiteNoiseMiddleware") + 1
    )


def test_the_headers_every_page_carries(client):
    response = client.get(reverse("account_login"))
    csp = response["Content-Security-Policy"]
    for directive in (
        "default-src 'self'", "script-src 'self'", "style-src 'self'", "object-src 'none'",
        "base-uri 'none'", "form-action 'self'", "frame-ancestors 'none'",
    ):  # fmt: skip
        assert directive in csp
    assert "unsafe" not in csp and "*" not in csp and "http" not in csp
    assert response["X-Frame-Options"] == "DENY"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["Referrer-Policy"] == "same-origin"
    assert response["Cross-Origin-Opener-Policy"] == "same-origin"


# --- logs ---


def log_record(error=None, **extra):
    exc_info = (type(error), error, error.__traceback__) if error else None
    record = logging.LogRecord("django.request", logging.ERROR, __file__, 1, "%s: %s", None, None)
    record.msg, record.args, record.exc_info = "%s: %s", ("Internal Server Error", "/x/"), exc_info
    for name, value in extra.items():
        setattr(record, name, value)
    return record


def raised(make):
    try:
        make()
    except Exception as error:
        return error


def test_safe_formatter_logs_where_and_what_kind_never_the_message():
    def fail():
        try:
            raise KeyError("merchant name 4500123412341234")
        except KeyError as cause:
            raise ValueError("row values: secret-token") from cause

    text = logs.SafeFormatter("%(message)s").format(log_record(raised(fail)))
    assert "builtins.ValueError (message withheld)" in text
    assert "caused by: builtins.KeyError (message withheld)" in text
    assert "test_hardening.py" in text and "in fail" in text
    assert "secret-token" not in text.replace('raise ValueError("row values: secret-token")', "")
    assert "4500123412341234" not in text.replace('KeyError("merchant name 4500123412341234")', "")


def test_route_path_logs_the_url_pattern_never_the_path(rf):
    from django.urls import resolve

    request = rf.get("/invite/the-secret-code/")
    request.resolver_match = resolve(request.path)
    record = log_record(request=request, status_code=500)
    assert logs.RoutePath().filter(record) is True
    assert record.getMessage() == "500 GET invite/<str:code>/"
    unresolved = rf.post("/nowhere/secret/")
    unresolved.resolver_match = None
    record = log_record(request=unresolved, status_code=404)
    logs.RoutePath().filter(record)
    assert record.getMessage() == "404 POST (no route)"


def test_route_path_leaves_other_records_alone():
    record = log_record()
    logs.RoutePath().filter(record)
    assert record.getMessage() == "Internal Server Error: /x/"
