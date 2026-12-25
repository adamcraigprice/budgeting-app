import hashlib
import hmac
import time
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.contrib.auth.views import redirect_to_login
from django.core.cache import cache
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import resolve_url
from django.utils.cache import add_never_cache_headers
from django.utils.http import url_has_allowed_host_and_scheme


class NoStoreMiddleware:
    """`Cache-Control: no-store` (and private, no-cache) on every page and JSON answer that
    doesn't set its own, so a browser or proxy never keeps a copy of someone's finances: the
    Back button after signing out asks the server again. Static files never get here (WhiteNoise
    answers them first, with their own long-lived headers)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not response.has_header("Cache-Control"):
            add_never_cache_headers(response)
        return response


class SignedOutHtmxMiddleware:
    """A part of a page asked for after the session ended (30 idle minutes) would come back as
    the whole sign-in page, squeezed into that part. This has htmx reload the page instead,
    which goes to sign-in and then back here."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.headers.get("HX-Request") != "true" or response.status_code != 302:
            return response
        if urlsplit(response["Location"]).path != resolve_url(settings.LOGIN_URL):
            return response
        return HttpResponse(status=204, headers={"HX-Refresh": "true"})


SENT_WHILE_SIGNED_OUT = (
    "You were signed out, so what you just sent wasn't saved. Sign in, then send it again."
)


def is_page_post(request):
    """Whether this is a form a browser sent as a page of its own: not htmx, not a script."""
    return (
        request.method == "POST"
        and request.headers.get("HX-Request") != "true"
        and request.headers.get("Sec-Fetch-Mode", "navigate") == "navigate"
    )


def page_it_was_on(request):
    """The page of ours a form was sent from, as a path, or home when the browser didn't say."""
    page = request.headers.get("Referer", "")
    if url_has_allowed_host_and_scheme(page, request.get_host(), request.is_secure()):
        return urlsplit(page)._replace(scheme="", netloc="", fragment="").geturl()
    return resolve_url(settings.LOGIN_REDIRECT_URL)


class SignInRequiredMiddleware(LoginRequiredMiddleware):
    """Django's rule that every page needs a sign-in unless it says otherwise. A form sent after
    the session ended (30 idle minutes) gets a reason on the sign-in page, and comes back to the
    page it was on rather than to the address it was sent to. What was typed isn't kept."""

    def handle_no_permission(self, request, view_func):
        if not is_page_post(request):
            return super().handle_no_permission(request, view_func)
        messages.warning(request, SENT_WHILE_SIGNED_OUT)
        return redirect_to_login(page_it_was_on(request))


SENT_FORMS_KEY = "sent_forms"
SENT_FORMS_KEPT = 20
SENT_TWICE = "That was sent twice, so it was only done once."
STILL_BEING_SENT = (
    "Your first press is still being saved. Check whether it's there before you send it again."
)
# How long a form is held for the request acting on it. One killed half-way never lets go, so this
# is also how long the same form can't be sent again after that (a fresh page can, at once).
CLAIM_SECONDS = 60
# How long where it went is kept outside the session: the longest a request can run (vercel.json),
# since one that started earlier saves the session as it was then, without the note.
WENT_SECONDS = 300
# How long a second copy waits, once, for the first to finish.
TWIN_WAIT_SECONDS = 1
# Pages that ask who you are before anything is done.
ASKS_WHO_YOU_ARE = ("account_login", "account_reauthenticate", "mfa_reauthenticate")


class SentTwiceMiddleware:
    """A form that arrives again exactly as it was (reloading after a connection dropped before
    the answer came, or a double press without JavaScript) isn't acted on twice: it goes where
    the first one went, and says so. Every page gives its forms a CSRF token of its own, so the
    same path and body means the same form on the same page. The session keeps a hash of the last
    few forms that were done, which is every redirect but one to sign-in or with an error; a form
    that came back with a mistake to fix, and htmx and script requests, are left alone.

    Two copies can be here at once, before there's anything in the session, so a form is claimed
    in the cache before it's acted on (`cache.add`, as users/login.py does) and let go unless it
    was done. The second copy waits a moment, then goes where the first one went, is acted on
    itself if the first was let go, or says the first is still being saved."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        key = self.key_for(request)
        if key is None:
            return self.get_response(request)
        went = request.session.get(SENT_FORMS_KEY, {}).get(key)
        # Named before the view, which may give the session a new key.
        claim = self.claim_name(request, key)
        for wait in (TWIN_WAIT_SECONDS, 0):
            if not went and cache.add(claim, "", timeout=CLAIM_SECONDS):
                return self.act(request, key, claim)
            went = went or cache.get(claim)
            if went:
                messages.info(request, SENT_TWICE)
                return HttpResponseRedirect(went)
            time.sleep(wait)
        messages.warning(request, STILL_BEING_SENT)
        return HttpResponseRedirect(page_it_was_on(request))

    def act(self, request, key, claim):
        went = None
        try:
            response = self.get_response(request)
            if self.was_done(request, response):
                went = response["Location"]
                sent = [*request.session.get(SENT_FORMS_KEY, {}).items(), (key, went)]
                request.session[SENT_FORMS_KEY] = dict(sent[-SENT_FORMS_KEPT:])
        finally:
            if went:
                cache.set(claim, went, timeout=WENT_SECONDS)
            else:
                cache.delete(claim)
        return response

    @staticmethod
    def claim_name(request, key):
        # A keyed hash: the cache (the database in production) never holds the session's key.
        raw = f"{request.session.session_key}|{key}".encode()
        digest = hmac.new(settings.SECRET_KEY.encode(), raw, hashlib.sha256).hexdigest()
        return f"sent_form:{digest}"

    @staticmethod
    def was_done(request, response):
        # Signing out or deleting the account ends the session there would be a note in.
        if response.status_code != 302 or not request.user.is_authenticated:
            return False
        path = urlsplit(response["Location"]).path
        if path in {resolve_url(name) for name in ASKS_WHO_YOU_ARE}:
            return False
        # Django has no public way to look at this request's messages without using them up.
        return all(m.level < messages.WARNING for m in request._messages._queued_messages)

    @staticmethod
    def key_for(request):
        if (
            not is_page_post(request)
            or request.content_type != "application/x-www-form-urlencoded"
            or not request.user.is_authenticated
            or b"csrfmiddlewaretoken=" not in request.body
        ):
            return None
        return hashlib.sha256(request.path.encode() + b"\n" + request.body).hexdigest()


# Browser features this app never uses, switched off for every page and anything a page
# embeds. A script that got onto a page couldn't turn on the camera or ask where you are.
PERMISSIONS_POLICY = ", ".join(
    f"{feature}=()"
    for feature in (
        "accelerometer",
        "autoplay",
        "camera",
        "display-capture",
        "geolocation",
        "gyroscope",
        "hid",
        "magnetometer",
        "microphone",
        "midi",
        "payment",
        "screen-wake-lock",
        "serial",
        "usb",
        "xr-spatial-tracking",
    )
)
# Plaid Link runs in Plaid's own iframe on these pages, and some banks' sign-ins inside it
# use features of their own (a camera for ID checks, passkeys), so they get no policy.
PERMISSIONS_POLICY_EXEMPT = frozenset({"plaid_link", "plaid_reconnect"})


class PermissionsPolicyMiddleware:
    """`Permissions-Policy` on every answer except the Plaid Link pages. Nothing the user
    sees: the browser just refuses those features."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        match = getattr(request, "resolver_match", None)
        if match is not None and match.url_name in PERMISSIONS_POLICY_EXEMPT:
            return response
        response.headers.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
        return response
