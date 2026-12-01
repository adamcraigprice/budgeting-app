"""pytest: in-memory SQLite and a fixed throwaway secret, so tests never need real keys."""

import os

os.environ["DJANGO_SECRET_KEY"] = "test-only-secret-key-not-used-anywhere-else"
os.environ["DATABASE_URL"] = "sqlite://:memory:"
# Throwaway Fernet key (32 zero bytes), never used outside tests.
os.environ["FIELD_ENCRYPTION_KEY"] = "A" * 43 + "="
os.environ["BLIND_INDEX_KEY"] = "test-only-blind-index-key-not-used-anywhere-else"

from .base import *  # noqa: E402, F403

DEBUG = False
ALLOWED_HOSTS = ["testserver"]

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
# Serve static files through the finders, so tests need no collectstatic.
WHITENOISE_AUTOREFRESH = True

# Owned models and views that exercise apps/core (tests/testapp); never installed elsewhere.
INSTALLED_APPS = [*INSTALLED_APPS, "tests.testapp"]  # noqa: F405

# Tests that need a secret set one with override_settings; a CRON_SECRET in the environment
# must not make the cron open by default.
CRON_SECRET = ""

# Tests sign in many times a second; test_signin_guard.py turns the repeat-press guard back on.
SIGNIN_REPEAT_WINDOW_SECONDS = 0
