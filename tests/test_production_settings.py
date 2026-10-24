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
