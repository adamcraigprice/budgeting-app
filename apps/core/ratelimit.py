"""Rate limits for our own endpoints, on allauth's limiter: the same cache (the shared
DatabaseCache in production), the same client IP (`X-Real-IP` there) and the same
`ACCOUNT_RATE_LIMITS` setting as its own limits (decisions.md, "Hardening pass").

allauth's public `ratelimit.consume` never counts a GET, and the daily cron is one, so this
calls the function behind it. `apps/core/tests/test_ratelimit.py` fails if an upgrade changes it.
"""

from allauth.core.internal import ratelimit as _allauth
from django.shortcuts import render

TOO_MANY = "Too many requests. Wait a minute, then try again."


def allow(request, action, *, user=None, key=None):
    """Counts one hit of `action` (a name in ACCOUNT_RATE_LIMITS) and says whether it's within
    the limit. A rate per user counts `user` (default request.user), per ip the client's
    address, per key the `key` given. GETs count too."""
    usage = _allauth.consume(
        request, app="allauth.account", action=action, user=user, key=key, limit_get=True
    )
    return usage is not None


def too_many(request):
    """The 429 page (templates/429.html, also what allauth's own limits answer with)."""
    return render(request, "429.html", status=429)
