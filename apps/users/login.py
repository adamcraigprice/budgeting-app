"""The sign-in page around allauth's: a repeated press of Sign in within a few seconds is
refused before the password is checked (so it can't count toward django-axes's lockout or be
used to guess faster), and after a failed attempt the page says how many tries are left before
sign-in pauses for this email from this network."""

import hashlib
import hmac

from allauth.account import views as allauth_views
from allauth.account.internal.stagekit import LOGIN_SESSION_KEY
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.core.cache import cache
from django.shortcuts import redirect

from .adapters import client_ip, lockout_username

TOO_FAST = "You pressed Sign in more than once. Wait a moment, then press it once."


def _press_key(request, email):
    # A keyed hash: the cache (the database in production) never holds the address.
    raw = f"{email}|{client_ip(request) or ''}".encode()
    digest = hmac.new(settings.SECRET_KEY.encode(), raw, hashlib.sha256).hexdigest()
    return f"signin_press:{digest}"


def first_press(request, email):
    """True for the first Sign in press for this email from this address in the window."""
    window = settings.SIGNIN_REPEAT_WINDOW_SECONDS
    return window <= 0 or cache.add(_press_key(request, email), 1, timeout=window)


def attempts_left(request, email):
    """Failed sign-ins left before axes pauses this email from this address, or None when
    there are none on record."""
    from axes.models import AccessAttempt

    attempt = (
        AccessAttempt.objects.filter(username=email, ip_address=client_ip(request))
        .order_by("-attempt_time")
        .first()
    )
    if attempt is None:
        return None
    return max(settings.AXES_FAILURE_LIMIT - attempt.failures_since_start, 0)


@login_not_required
def login(request, *args, **kwargs):
    signed_in = request.user.is_authenticated
    if signed_in or LOGIN_SESSION_KEY in request.session:
        # The first press of a double press signed in, or got as far as the 2FA code: there's
        # nothing left to warn about.
        for message in messages.get_messages(request):
            if message.message != TOO_FAST:
                messages.add_message(request, message.level, message.message, message.extra_tags)
    posted = request.method == "POST" and not signed_in
    email = lockout_username(request, None) if posted else ""
    if email and not first_press(request, email):
        messages.warning(request, TOO_FAST)
        return redirect(request.get_full_path())
    response = allauth_views.login(request, *args, **kwargs)
    if email and response.status_code == 200 and getattr(response, "context_data", None):
        response.context_data["attempts_left"] = attempts_left(request, email)
        response.context_data["lockout_minutes"] = int(
            settings.AXES_COOLOFF_TIME.total_seconds() // 60
        )
        if response.is_rendered:
            # allauth renders its form response itself; render again with the count.
            response.content = response.rendered_content
    return response
