from urllib.parse import urlsplit

from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import resolve_url
from django.utils.cache import add_never_cache_headers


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
