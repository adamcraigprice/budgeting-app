import hmac

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import (
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseServerError,
    JsonResponse,
)
from django.shortcuts import redirect
from django.template import loader
from django.templatetags.static import static
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST
from django.views.generic import ListView

from . import audit_log, cron, navigation, ratelimit
from .forms import AuditFilterForm, OwnedModelForm
from .models import AuditEvent
from .timebudget import TimeBudget


def has_cron_secret(request):
    """True only for `Authorization: Bearer <CRON_SECRET>`, compared in constant time. An unset
    CRON_SECRET matches nothing, not even an empty token."""
    secret = settings.CRON_SECRET
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if not secret or scheme != "Bearer":
        return False
    return hmac.compare_digest(token.encode(), secret.encode())


@login_not_required
@require_GET
def cron_daily(request):
    """Vercel's daily cron (GET with the secret as a Bearer token). Answers with counts only: a
    bare 401 without the secret, a bare 429 for more runs than ACCOUNT_RATE_LIMITS allows."""
    if not has_cron_secret(request):
        return HttpResponse(status=401)
    # Only runs count: a request without the secret costs nothing, so it isn't worth a cache
    # write, while a run is up to 240 seconds of work. Vercel calls once a day.
    if not ratelimit.allow(request, "cron_run", key="daily"):
        return HttpResponse(status=429)
    result = cron.run_daily(TimeBudget(settings.CRON_TIME_BUDGET_SECONDS))
    return JsonResponse(result.as_dict())


@login_not_required
@require_GET
def manifest(request):
    """The web app manifest: what makes "Add to Home Screen" install Copia as an app, with its
    icon, no browser bars and the everyday actions on a long press. No service worker: money
    pages are never kept on the device (NoStoreMiddleware), so there is nothing to show
    offline."""

    def icon(name, size, purpose="any"):
        src = static(f"icons/{name}.png")
        return {
            "src": src,
            "sizes": f"{size}x{size}",
            "type": "image/png",
            "purpose": purpose,
        }

    data = {
        "name": "Copia",
        "short_name": "Copia",
        "description": "Your budget, net worth and plan, with an assistant that knows them.",
        "id": "/",
        "start_url": reverse("home"),
        "scope": "/",
        "display": "standalone",
        "background_color": "#f6f6f4",
        "theme_color": "#f6f6f4",
        "icons": [
            icon("icon-192", 192),
            icon("icon-512", 512),
            icon("icon-maskable-512", 512, "maskable"),
        ],
        "shortcuts": [
            {"name": "Ask the assistant", "short_name": "Ask", "url": reverse("ai_chat")},
            {
                "name": "Import a statement",
                "short_name": "Import",
                "url": reverse("import_upload"),
            },
            {
                "name": "Add a transaction",
                "short_name": "Add",
                "url": reverse("transaction_create"),
            },
        ],
    }
    response = JsonResponse(data, content_type="application/manifest+json")
    # Private: a signed-in request for it can come back with the session's cookie.
    response["Cache-Control"] = "private, max-age=86400"
    return response


def server_error(request):
    """handler500: templates/500.html with the theme cookie and nothing else (no context
    processors, session or database: one of them may be what failed)."""
    context = {"theme": navigation.theme_of(request)}
    return HttpResponseServerError(loader.get_template("500.html").render(context))


@require_POST
def set_theme(request):
    """The account menu's System/Light/Dark buttons. The choice lives in a cookie, so base.html
    sets `data-theme` before anything draws (no flash, no inline script), and it works without JS.
    "system" deletes the cookie. Goes back to `next` when it's one of our own URLs."""
    theme = request.POST.get("theme")
    if theme not in navigation.THEMES:
        return HttpResponseBadRequest()
    next_url = request.POST.get("next", "")
    safe = url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    response = redirect(next_url if safe else "home")
    if theme == "system":
        response.delete_cookie(navigation.THEME_COOKIE, samesite="Lax")
    else:
        response.set_cookie(
            navigation.THEME_COOKIE,
            theme,
            max_age=60 * 60 * 24 * 365,
            secure=settings.SESSION_COOKIE_SECURE,
            httponly=True,
            samesite="Lax",
        )
    return response


class OwnedObjectMixin:
    """For class-based views over an OwnedModel: the queryset is the signed-in user's rows only,
    so another user's object is a 404, and OwnedModelForms get `user=`. Put it before the Django
    view class. Writes still go through services (form_valid calls them, not form.save())."""

    def get_queryset(self):
        queryset, user = super().get_queryset(), self.request.user
        return queryset.filter(user=user) if user.is_authenticated else queryset.none()

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        if issubclass(self.get_form_class(), OwnedModelForm):
            kwargs["user"] = self.request.user
        return kwargs


class AuditLog(ListView):
    """request.user's change log, newest first: who made each change (them, the AI through a
    proposal they confirmed, or the app itself), what changed, and the proposal behind an AI
    change. Read-only: nothing here edits or deletes an event."""

    template_name = "core/audit_log.html"
    paginate_by = 50

    def get_queryset(self):
        self.filter_form = AuditFilterForm(self.request.GET or None, user=self.request.user)
        events = AuditEvent.objects.for_user(self.request.user).select_related("proposal")
        return self.filter_form.filter(events).order_by("-created_at", "-id")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["filter_form"] = self.filter_form
        context["entries"] = [audit_log.present(event) for event in context["object_list"]]
        return context
