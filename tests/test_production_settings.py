"""Production settings pass `check --deploy` with no warnings, and carry the HTTPS, cookie and HSTS
settings the Auth task added. /ship relies on the first test."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PRODUCTION_ENV = {
    "PATH": os.environ["PATH"],
    "DJANGO_SETTINGS_MODULE": "config.settings.production",
    # Long and random-looking, as check --deploy requires; used only by this test.
    "DJANGO_SECRET_KEY": "deploy-check-" + "x7Qp2LmZ9vR4tB8nW3kY6hJ1cF5dG0sA" * 2,
    "FIELD_ENCRYPTION_KEY": "A" * 43 + "=",
    "BLIND_INDEX_KEY": "deploy-check-blind-index-key-only-for-this-test",
    "DATABASE_URL": "sqlite://:memory:",
    "DJANGO_ALLOWED_HOSTS": "budget.example.com",
    "APP_BASE_URL": "https://budget.example.com",
    "EMAIL_URL": "smtp+tls://mailer:not-a-real-password@smtp.example.com:587",
    "DEFAULT_FROM_EMAIL": "Budget <noreply@budget.example.com>",
}


def run(*args):
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        env=PRODUCTION_ENV,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_check_deploy_passes_with_no_warnings():
    result = run("manage.py", "check", "--deploy", "--fail-level", "WARNING")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "no issues" in result.stdout


def test_production_hardening_settings():
    code = (
        "import django; django.setup(); from django.conf import settings as s; "
        "print(s.SECURE_SSL_REDIRECT, s.SESSION_COOKIE_SECURE, s.CSRF_COOKIE_SECURE, "
        "s.CSRF_COOKIE_HTTPONLY, s.SECURE_HSTS_SECONDS, s.SECURE_HSTS_INCLUDE_SUBDOMAINS, "
        "s.CSRF_TRUSTED_ORIGINS, s.ALLAUTH_TRUSTED_CLIENT_IP_HEADER, s.SESSION_COOKIE_AGE)"
    )
    result = run("-c", code)
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == [
        "True", "True", "True", "True", "31536000", "True",
        "['https://budget.example.com']", "X-Real-IP", "1800",
    ]  # fmt: skip


def test_a_deployments_own_vercel_url_is_allowed_and_no_other_vercel_host():
    code = (
        "import django; django.setup(); from django.conf import settings as s; "
        "print(s.ALLOWED_HOSTS, s.CSRF_TRUSTED_ORIGINS)"
    )
    plain = run("-c", code)
    assert plain.returncode == 0, plain.stderr
    assert plain.stdout.strip() == ("['budget.example.com'] ['https://budget.example.com']")
    env = {**PRODUCTION_ENV, "VERCEL_URL": "budget-abc123-team.vercel.app"}
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == (
        "['budget.example.com', 'budget-abc123-team.vercel.app'] "
        "['https://budget.example.com', 'https://budget-abc123-team.vercel.app']"
    )


def test_production_requires_app_base_url():
    env = {k: v for k, v in PRODUCTION_ENV.items() if k != "APP_BASE_URL"}
    result = subprocess.run(
        [sys.executable, "-c", "import django; django.setup()"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode != 0
    assert "APP_BASE_URL" in result.stderr


def test_production_uses_a_shared_database_cache_and_neon_connection_settings():
    env = {**PRODUCTION_ENV, "DATABASE_URL": "postgres://app:pw@ep-x-pooler.example.neon.tech/app"}
    code = (
        "import django; django.setup(); from django.conf import settings as s; "
        "d = s.DATABASES['default']; c = s.CACHES['default']; "
        "print(c['BACKEND'], c['LOCATION'], d['CONN_MAX_AGE'], "
        "d['DISABLE_SERVER_SIDE_CURSORS'], d['OPTIONS']['sslmode'])"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True,
        timeout=60, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == [
        "django.core.cache.backends.db.DatabaseCache", "django_cache", "0", "True", "require",
    ]  # fmt: skip


def test_a_stricter_sslmode_in_the_url_is_kept():
    url = "postgres://app:pw@ep-x-pooler.example.neon.tech/app?sslmode=verify-full"
    code = (
        "import django; django.setup(); from django.conf import settings as s; "
        "print(s.DATABASES['default']['OPTIONS']['sslmode'])"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, env={**PRODUCTION_ENV, "DATABASE_URL": url},
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "verify-full"


def test_a_brevo_email_url_parses_with_an_encoded_login():
    url = "smtp+tls://a1b2c3%40smtp-brevo.com:xsmtpsib-not-real@smtp-relay.brevo.com:587"
    code = (
        "import django; django.setup(); from django.conf import settings as s; "
        "o = s.MAILERS['default']['OPTIONS']; "
        "print(o['host'], o['port'], o['username'], o['use_tls'], o['use_ssl'])"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, env={**PRODUCTION_ENV, "EMAIL_URL": url},
        capture_output=True, text=True, timeout=60, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == [
        "smtp-relay.brevo.com", "587", "a1b2c3@smtp-brevo.com", "True", "False",
    ]  # fmt: skip


# Runs the real middleware stack with production settings (HTTPS redirect, hosts, CSP) and
# expects a bare 401 before any job or database is touched. /ship relies on this test.
CRON_PROBE = """
import django; django.setup()
from django.test import Client
c = Client()
kw = {"secure": True, "HTTP_HOST": "budget.example.com"}
print(c.get("/cron/daily/", **kw).status_code)
print(c.get("/cron/daily/", HTTP_AUTHORIZATION="Bearer wrong-secret-of-enough-length", **kw)
      .status_code)
print(c.get("/cron/daily/", HTTP_AUTHORIZATION="cron-secret-only-for-this-test-123", **kw)
      .status_code)
"""


def test_cron_rejects_requests_without_the_secret_with_production_settings():
    env = {**PRODUCTION_ENV, "CRON_SECRET": "cron-secret-only-for-this-test-123"}
    # The right secret gets through, so the 401s above it come from the secret check.
    accepted = (
        "from django.core.management import call_command; call_command('migrate', verbosity=0); "
        # The run is counted against its rate limit in the cache, as the build makes it.
        "call_command('createcachetable', verbosity=0); "
        "r = c.get('/cron/daily/', HTTP_AUTHORIZATION='Bearer cron-secret-only-for-this-test-123', "
        "**kw); print(r.status_code, r['Content-Type'])"
    )
    result = subprocess.run(
        [sys.executable, "-c", CRON_PROBE + accepted], cwd=ROOT, env=env, capture_output=True,
        text=True, timeout=120, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["401", "401", "401", "200", "application/json"]


def test_cron_rejects_every_request_when_the_secret_is_unset_in_production():
    probe = CRON_PROBE.replace("cron-secret-only-for-this-test-123", "Bearer ")
    result = subprocess.run(
        [sys.executable, "-c", probe], cwd=ROOT, env=PRODUCTION_ENV, capture_output=True,
        text=True, timeout=60, check=False,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["401", "401", "401"]


# A crash on a URL that holds an invite code, with production's logging: stderr names the
# exception's class, the URL pattern and our own frames, never the message or the code.
LOG_PROBE = """
import django; django.setup()
from django.conf import settings
from django.test import Client
from apps.users import services
# No collectstatic here, so no manifest for the pages' stylesheet link.
settings.STORAGES["staticfiles"]["BACKEND"] = (
    "django.contrib.staticfiles.storage.StaticFilesStorage"
)
def fail(code):
    raise RuntimeError("EXCEPTION-TEXT-" + "THAT-MUST-NOT-BE-LOGGED")
services.find_usable_invite = fail
c = Client(raise_request_exception=False)
r = c.get("/invite/INVITE-CODE-IN-THE-PATH/", secure=True, HTTP_HOST="budget.example.com")
print(r.status_code, r["Cache-Control"], "Something went wrong" in r.content.decode())
r = c.get("/no-such/PATH-OF-A-404/", secure=True, HTTP_HOST="budget.example.com")
print(r.status_code)
"""


def test_production_logs_have_no_exception_text_and_no_request_path():
    result = run("-c", LOG_PROBE)
    assert result.returncode == 0, result.stderr
    assert result.stdout.split()[0] == "500" and "no-store" in result.stdout
    assert result.stdout.split()[-2:] == ["True", "404"]
    log = result.stderr
    assert "ERROR django.request: 500 GET invite/<str:code>/" in log
    assert "builtins.RuntimeError (message withheld)" in log
    assert "apps/users/views.py" in log
    assert "WARNING django.request: 404 GET (no route)" in log
    assert "THAT-MUST-NOT-BE-LOGGED" not in log.replace(
        'RuntimeError("EXCEPTION-TEXT-" + "THAT-MUST-NOT-BE-LOGGED")', ""
    )
    assert "INVITE-CODE-IN-THE-PATH" not in log
    assert "PATH-OF-A-404" not in log


def test_production_log_handlers_and_levels():
    code = (
        "import django; django.setup(); import logging; "
        "print([type(h).__name__ for h in logging.getLogger('django').handlers], "
        "[type(h).__name__ for h in logging.getLogger().handlers], logging.getLogger().level, "
        "logging.getLogger('axes').level, "
        "[logging.getLogger(n).isEnabledFor(logging.INFO) for n in "
        "('httpx2', 'httpcore2', 'httpx', 'openai', 'anthropic', 'plaid', 'urllib3')], "
        "[logging.getLogger(n).isEnabledFor(logging.INFO) for n in "
        "('apps.users.deletion', 'django.request')])"
    )
    result = run("-c", code)
    assert result.returncode == 0, result.stderr
    # Root at WARNING, so a library's INFO lines (the AI SDKs' HTTP client logs every URL, and
    # a Cloudflare URL holds the account ID) never reach the logs; our code and Django stay at
    # INFO; axes at WARNING, so a successful sign-in's email and address aren't logged.
    assert result.stdout.strip() == (
        "[] ['StreamHandler'] 30 30 [False, False, False, False, False, False, False] [True, True]"
    )
