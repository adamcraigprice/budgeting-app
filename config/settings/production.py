"""Vercel + Neon: HTTPS only, secure cookies, HSTS. CSP and the idle timeout come from base."""

from .base import *  # noqa: F403
from .base import DATABASES, env

DEBUG = False
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS")
APP_BASE_URL = env.str("APP_BASE_URL")
CSRF_TRUSTED_ORIGINS = [APP_BASE_URL.rstrip("/")]

# Vercel sets VERCEL_URL to the running deployment's own hostname (no scheme), so that one
# deployment URL works as well as the stable domains. No other *.vercel.app host is allowed.
_deployment_host = env.str("VERCEL_URL", default="").strip().removeprefix("https://").rstrip("/")
if _deployment_host:
    ALLOWED_HOSTS = [*ALLOWED_HOSTS, _deployment_host]
    CSRF_TRUSTED_ORIGINS = [*CSRF_TRUSTED_ORIGINS, f"https://{_deployment_host}"]

# Neon's pooler is PgBouncer in transaction mode: no persistent connections or server-side cursors.
# TLS is required unless the URL asks for something stricter (verify-full).
DATABASES = {"default": {**DATABASES["default"], "CONN_MAX_AGE": 0}}
if DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql":
    DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True
    DATABASES["default"].setdefault("OPTIONS", {}).setdefault("sslmode", "require")

# Shared by every function instance, so allauth's rate limits hold across them. The table is made
# by `createcachetable` in scripts/vercel_build.py.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "django_cache",
    }
}

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# --- Email: Brevo SMTP from EMAIL_URL: smtp+tls://<login>:<SMTP key>@smtp-relay.brevo.com:587 ---
# (the login's @ written as %40). DEFAULT_FROM_EMAIL must be a sender verified in Brevo.
_email = env.email_url("EMAIL_URL")
MAILERS = {
    "default": {
        "BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "OPTIONS": {
            "host": _email["EMAIL_HOST"],
            "port": _email["EMAIL_PORT"],
            "username": _email["EMAIL_HOST_USER"],
            "password": _email["EMAIL_HOST_PASSWORD"],
            "use_tls": _email.get("EMAIL_USE_TLS", False),
            "use_ssl": _email.get("EMAIL_USE_SSL", False),
            "timeout": 10,
        },
    }
}
DEFAULT_FROM_EMAIL = env.str("DEFAULT_FROM_EMAIL")
SERVER_EMAIL = DEFAULT_FROM_EMAIL

# --- HTTPS: Vercel terminates TLS and sets X-Forwarded-Proto ---
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
# htmx reads the token from the page (hx-headers in base.html), never from the cookie.
CSRF_COOKIE_HTTPONLY = True
SECURE_HSTS_SECONDS = 60 * 60 * 24 * 365
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
# Only a directive; nothing is submitted to the preload list (*.vercel.app is already on it).
SECURE_HSTS_PRELOAD = True
SECURE_REFERRER_POLICY = "same-origin"

# Vercel overwrites X-Real-IP (and X-Forwarded-For) with the client's address, so it can't be
# spoofed (Vercel's request-headers docs). Lockouts and allauth rate limits key on it.
ALLAUTH_TRUSTED_CLIENT_IP_HEADER = "X-Real-IP"
ACCOUNT_DEFAULT_HTTP_PROTOCOL = "https"

# --- Logs: stderr (Vercel keeps it), without exception messages or request paths ---
# apps/core/logs.py says why. Django's own handlers are dropped: its console one is DEBUG-only
# and mail_admins would email request details. INFO lets our count-only lines through.
# A failed sign-in is still logged by axes with the email, address, browser and path it came from.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "safe": {
            "()": "apps.core.logs.SafeFormatter",
            "format": "%(levelname)s %(name)s: %(message)s",
        }
    },
    "filters": {"route_path": {"()": "apps.core.logs.RoutePath"}},
    "handlers": {
        "stderr": {
            "class": "logging.StreamHandler",
            "formatter": "safe",
            "filters": ["route_path"],
        }
    },
    # Root at WARNING: libraries log full request URLs at INFO (the AI SDKs' HTTP client does,
    # and a Cloudflare URL holds the account ID), so only our own code and Django get INFO.
    "root": {"handlers": ["stderr"], "level": "WARNING"},
    "loggers": {
        "apps": {"level": "INFO"},
        "django": {"handlers": [], "level": "INFO", "propagate": True},
        # At INFO axes would name the email and address of every sign-in; failures stay.
        "axes": {"level": "WARNING"},
    },
}
