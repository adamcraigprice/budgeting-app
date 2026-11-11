import hmac

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST
from django.views.generic import ListView

from . import audit_log, cron, navigation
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
    """Vercel's daily cron (GET with the secret as a Bearer token). Answers with counts only."""
    if not has_cron_secret(request):
        return HttpResponse(status=401)
    result = cron.run_daily(TimeBudget(settings.CRON_TIME_BUDGET_SECONDS))
    return JsonResponse(result.as_dict())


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
