"""Settings shared by every environment. Values come from the environment, never literals."""

from datetime import timedelta
from pathlib import Path

import dj_database_url
import environ
from django.utils.csp import CSP

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
# Locally, read .env if present; real environment variables always win.
env.read_env(BASE_DIR / ".env", overwrite=False)

SECRET_KEY = env.str("DJANGO_SECRET_KEY")
# Fernet key(s) for data at rest, comma-separated; the first encrypts (apps/core/crypto.py).
FIELD_ENCRYPTION_KEY = env.str("FIELD_ENCRYPTION_KEY")
# HMAC key for blind indexes (lookups on encrypted data). Never rotated: hashes can't be rebuilt
# where only the hash is stored.
BLIND_INDEX_KEY = env.str("BLIND_INDEX_KEY")
DEBUG = False
# Vercel sets VERCEL=1 on its builds and functions; the demo tooling refuses to run there.
ON_VERCEL = env.bool("VERCEL", default=False)
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])
APP_BASE_URL = env.str("APP_BASE_URL", default="http://localhost:8000")
# Vercel sends it as a Bearer token to /cron/daily/; unset (locally) rejects every request.
CRON_SECRET = env.str("CRON_SECRET", default="")
# How long one cron request keeps working, well under Vercel's 300-second function limit.
CRON_TIME_BUDGET_SECONDS = 240

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "whitenoise.runserver_nostatic",
    "django.contrib.staticfiles",
    "django_htmx",
    "rest_framework",
    "allauth",
    "allauth.account",
    "allauth.mfa",
    "axes",
    "apps.core",
    "apps.banking",
    "apps.transactions",
    "apps.imports",
    "apps.budgets",
    "apps.planning",
    "apps.insights",
    "apps.plaid_sync",
    "apps.ai",
    # Last, so its admin.py can unregister what the apps above put in the admin.
    "apps.users",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    # After WhiteNoise: static files keep their own caching, everything else is never stored.
    "apps.core.middleware.NoStoreMiddleware",
    "apps.core.middleware.PermissionsPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.core.middleware.SignedOutHtmxMiddleware",
    # Every view needs a login unless marked @login_not_required (allauth marks its own).
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
    # A 2FA code this session before recovery codes, 2FA, email or password pages (staff skip
    # the code at sign-in, so a password alone mustn't reach them).
    "apps.users.mfa.StepUpMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    # After messages and the user: a form sent again as it was goes where the first one went.
    "apps.core.middleware.SentTwiceMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    # Last, so it sees the response of a locked-out login.
    "axes.middleware.AxesMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.layout",
                "apps.plaid_sync.context_processors.reconnect_banner",
                "apps.ai.context_processors.assistant",
            ],
        },
    },
]

DATABASES = {"default": dj_database_url.parse(env.str("DATABASE_URL"))}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "users.User"
AUTHENTICATION_BACKENDS = [
    # Axes first: it refuses locked-out credentials before any other backend checks them.
    "axes.backends.AxesStandaloneBackend",
    # allauth's, except a pending account's right password isn't a failure (apps/users/backends.py).
    "apps.users.backends.ApprovalAuthenticationBackend",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-ca"
FORMAT_MODULE_PATH = "config.formats"  # one way to write a date
TIME_ZONE = "America/Toronto"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

# --- Auth: allauth email login, approved signup, invites pre-approve (apps/users/adapters.py) ---
LOGIN_URL = "account_login"
LOGIN_REDIRECT_URL = "home"
ACCOUNT_ADAPTER = "apps.users.adapters.ApprovalAccountAdapter"
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
ACCOUNT_FORMS = {
    "signup": "apps.users.forms.SignupForm",
    "change_password": "apps.users.forms.ChangePasswordForm",
    "reset_password_from_key": "apps.users.forms.ResetPasswordKeyForm",
}
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION = True
ACCOUNT_CONFIRM_EMAIL_ON_GET = False
# No "remember me": the idle timeout below applies to every session.
ACCOUNT_SESSION_REMEMBER = False
# The sender and subject carry the name; the emails are branded in templates/account/email.
APP_NAME = "Copia"
ACCOUNT_EMAIL_SUBJECT_PREFIX = ""
# allauth's rate limits stay on as a second layer. Its failed-login limit is per IP only: its
# default per-email limit would let a stranger lock you out from everywhere, which axes avoids.
# "delete_account" is ours (users/forms.py): tries at the delete page's password and 2FA code,
# the same 5 per 15 minutes as a lockout.
# The rest are ours too, counted through core/ratelimit.py (decisions.md, "Hardening pass"):
# statement uploads and data exports per user, Plaid webhooks per sending IP (before anything is
# verified), cron runs that carried the right secret ("key": one count for the whole app), and
# the public sign-up review page per IP (GET and POST, before the signed link is checked).
ACCOUNT_RATE_LIMITS = {
    "login_failed": "10/m/ip",
    "delete_account": "5/15m/user",
    "import_upload": "60/m/user,300/h/user",
    # Reading a file to say what it is, before it's uploaded (each column change reads it again).
    "import_check": "120/m/user,900/h/user",
    "data_export": "10/h/user",
    "plaid_webhook": "120/m/ip",
    "cron_run": "6/h/key",
    "signup_review": "20/m/ip,100/h/ip",
}

# --- 2FA: TOTP + recovery codes, secrets encrypted by the adapter ---
MFA_ADAPTER = "apps.users.adapters.EncryptedMFAAdapter"
MFA_SUPPORTED_TYPES = ["totp", "recovery_codes"]
MFA_TOTP_ISSUER = "Copia"

# --- Login lockout: django-axes, per email + IP so a stranger can't lock you out everywhere ---
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=15)
# A second Sign in press for the same email from the same address within this many seconds is
# refused unchecked, so it never counts toward the lockout (apps/users/login.py).
SIGNIN_REPEAT_WINDOW_SECONDS = 3
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_RESET_ON_SUCCESS = True
AXES_USERNAME_CALLABLE = "apps.users.adapters.lockout_username"
AXES_CLIENT_IP_CALLABLE = "apps.users.adapters.client_ip"
AXES_LOCKOUT_TEMPLATE = "users/locked_out.html"
AXES_ENABLE_ADMIN = False
# Unset here, so the client IP is REMOTE_ADDR; production trusts its proxy's header.
ALLAUTH_TRUSTED_CLIENT_IP_HEADER = None

# --- Sessions: 30-minute idle timeout, reset by every request ---
SESSION_COOKIE_AGE = 30 * 60
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = True

# --- Content Security Policy (Django's built-in): only our own scripts and styles ---
# data: images are allauth's TOTP QR code. Plaid Link (cdn.plaid.com) is added in Milestone 2.
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF],
    "style-src": [CSP.SELF],
    "img-src": [CSP.SELF, "data:"],
    "connect-src": [CSP.SELF],
    "font-src": [CSP.SELF],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.NONE],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}
X_FRAME_OPTIONS = "DENY"

# --- DRF: JSON endpoints for charts (apps/insights), signed-in session users only ---
# JSON only: the browsable API's page would need inline scripts the CSP blocks.
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
}

# Django 6.1 mailers (replaces EMAIL_BACKEND). Console until production SMTP via EMAIL_URL lands
# in Milestone 6; the test runner swaps in the locmem backend on its own.
MAILERS = {"default": {"BACKEND": "django.core.mail.backends.console.EmailBackend"}}

# Uploads stay in memory; statements must never touch disk.
FILE_UPLOAD_HANDLERS = ["django.core.files.uploadhandler.MemoryFileUploadHandler"]
# The memory handler drops (rather than spools) a body over this size, so it sits above the 4 MB
# statement limit (checked in apps/imports) plus multipart overhead.
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
# An import review posts a category per row, up to 3,000 rows (apps/imports/parsers).
DATA_UPLOAD_MAX_NUMBER_FIELDS = 6200
