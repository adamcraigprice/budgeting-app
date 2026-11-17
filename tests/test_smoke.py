"""The skeleton boots: the home page renders with the vendored scripts, migrations match the
models, production settings load without DEBUG, and production collectstatic succeeds."""

import os
import subprocess
import sys
from io import StringIO
from pathlib import Path

import pytest
from django.contrib.staticfiles import finders
from django.core.management import call_command

ROOT = Path(__file__).resolve().parent.parent
VENDOR = ["vendor/htmx.min.js", "vendor/alpine-csp.min.js", "vendor/chart.umd.min.js"]
SPRITE = "vendor/icons.svg"


@pytest.mark.django_db
def test_home_page_renders_with_vendored_scripts(client, django_user_model):
    client.force_login(django_user_model.objects.create_user("smoke@example.com", "pw"))
    response = client.get("/")
    assert response.status_code == 200
    html = response.content.decode()
    for asset in VENDOR:
        assert f'src="/static/{asset}"' in html
    # No third-party script hosts: everything is served from our own static files.
    assert "cdn." not in html and "unpkg" not in html


@pytest.mark.parametrize("asset", VENDOR)
def test_vendored_scripts_exist(asset):
    path = finders.find(asset)
    assert path and Path(path).stat().st_size > 1000


def test_production_collectstatic_succeeds(tmp_path, settings, monkeypatch):
    # The production build runs collectstatic with the manifest storage, which fails on any
    # file referencing a missing one (e.g. a vendored script's source map).
    monkeypatch.setenv("DJANGO_ALLOWED_HOSTS", "example.com")
    monkeypatch.setenv("APP_BASE_URL", "https://example.com")
    monkeypatch.setenv("EMAIL_URL", "smtp+tls://mailer:not-a-real-password@smtp.example.com:587")
    monkeypatch.setenv("DEFAULT_FROM_EMAIL", "noreply@example.com")
    from config.settings import production

    settings.STATIC_ROOT = tmp_path
    settings.STORAGES = production.STORAGES
    call_command("collectstatic", "--noinput", stdout=StringIO())
    manifest = (tmp_path / "staticfiles.json").read_text()
    for asset in [*VENDOR, SPRITE]:
        assert asset in manifest


@pytest.mark.django_db
def test_no_missing_migrations():
    # Exits non-zero (SystemExit) if a model change has no migration.
    call_command("makemigrations", "--check", "--dry-run", stdout=StringIO())


def run_with_settings(module, **env_overrides):
    env = {
        "PATH": os.environ["PATH"],
        "DJANGO_SETTINGS_MODULE": module,
        "DJANGO_SECRET_KEY": "smoke-test-secret",
        "FIELD_ENCRYPTION_KEY": "A" * 43 + "=",
        "BLIND_INDEX_KEY": "smoke-test-blind-index-key-0123456789",
        "DATABASE_URL": "sqlite://:memory:",
        "DJANGO_ALLOWED_HOSTS": "example.com",
        "APP_BASE_URL": "https://example.com",
        "EMAIL_URL": "smtp+tls://mailer:not-a-real-password@smtp.example.com:587",
        "DEFAULT_FROM_EMAIL": "noreply@example.com",
        **env_overrides,
    }
    env = {k: v for k, v in env.items() if v is not None}
    code = (
        "import django; django.setup(); from django.conf import settings; "
        "print(settings.DEBUG, settings.ALLOWED_HOSTS, settings.AUTH_USER_MODEL)"
    )
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_production_settings_never_enable_debug():
    result = run_with_settings("config.settings.production", DJANGO_DEBUG="True")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False ['example.com'] users.User"


def test_production_settings_require_allowed_hosts():
    result = run_with_settings("config.settings.production", DJANGO_ALLOWED_HOSTS=None)
    assert result.returncode != 0
    assert "DJANGO_ALLOWED_HOSTS" in result.stderr


def test_settings_require_secret_key():
    result = run_with_settings("config.settings.local", DJANGO_SECRET_KEY=None)
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY" in result.stderr
