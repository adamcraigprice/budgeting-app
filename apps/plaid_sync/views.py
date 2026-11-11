from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import redirect, render
from django.template.defaultfilters import pluralize
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.views.generic import DeleteView, DetailView, FormView, TemplateView
from django.views.generic.detail import SingleObjectMixin

from apps.banking.models import Account
from apps.core import ratelimit
from apps.core.audit import Actor
from apps.core.timebudget import TimeBudget
from apps.core.views import OwnedObjectMixin

from . import services, sync, webhooks
from .forms import KeysForm, ReplaceKeysForm
from .models import Environment, PlaidCredentials, PlaidItem, Status

# Plaid Link has to load from Plaid's CDN, so only the Link page allows it (see link_csp).
LINK_SCRIPT = "https://cdn.plaid.com/link/v2/stable/link-initialize.js"
LINK_FRAME = "https://cdn.plaid.com/"
PUBLIC_TOKEN_MAX_LENGTH = 200

STATUS_MESSAGES = {
    Status.CONNECTED: "Plaid accepted these keys.",
    Status.SANDBOX_ONLY: (
        "Saved, but your Plaid team doesn't have Production access yet. "
        "Check again once Plaid approves it."
    ),
}


class Connections(TemplateView):
    """One card per environment: the saved keys (last 4 only) and their status, or a button
    to connect, then the institutions linked with them and their accounts."""

    template_name = "plaid_sync/connections.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        saved = {
            c.environment: c
            for c in PlaidCredentials.objects.for_user(user).prefetch_related("items__accounts")
        }
        context["environments"] = [
            {"value": value, "label": label, "credentials": saved.get(value)}
            for value, label in Environment.choices
        ]
        context["disconnected_accounts"] = Account.objects.for_user(user).filter(
            source="plaid", plaid_item__isnull=True, archived=False
        )
        return context


class SetupGuide(TemplateView):
    """How to get your own Plaid keys, from Sandbox to the Trial plan, and what the Trial
    plan's limits mean here. Static: it shows nothing about the user."""

    template_name = "plaid_sync/guide.html"


class CredentialsCreate(FormView):
    form_class = KeysForm
    template_name = "plaid_sync/credentials_form.html"

    def dispatch(self, request, *args, **kwargs):
        if kwargs["environment"] not in Environment.values:
            raise Http404
        self.environment = Environment(kwargs["environment"])
        existing = PlaidCredentials.objects.for_user(request.user).filter(
            environment=self.environment
        )
        if existing.exists():
            return redirect("plaid_credentials_replace", pk=existing.get().pk)
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        return super().get_context_data(environment=self.environment, **kwargs)

    def form_valid(self, form):
        try:
            credentials = services.connect(
                Actor.for_user(self.request.user),
                self.environment,
                form.cleaned_data["client_id"],
                form.cleaned_data["secret"],
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        _report(self.request, credentials)
        return redirect("plaid_connections")


class CredentialsReplace(OwnedObjectMixin, SingleObjectMixin, FormView):
    model = PlaidCredentials
    form_class = ReplaceKeysForm
    template_name = "plaid_sync/credentials_form.html"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "has_items": self.object.items.exists()}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["environment"] = Environment(self.object.environment)
        return context

    def form_valid(self, form):
        try:
            credentials = services.replace_keys(
                Actor.for_user(self.request.user),
                self.object,
                form.cleaned_data["client_id"],
                form.cleaned_data["secret"],
                disconnect=form.cleaned_data.get("disconnect", False),
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        _report(self.request, credentials)
        return redirect("plaid_connections")


class CredentialsCheck(OwnedObjectMixin, DetailView):
    """GET confirms (the Connections page posts here directly), POST checks the keys again."""

    model = PlaidCredentials
    template_name = "plaid_sync/credentials_confirm_check.html"

    def post(self, request, *args, **kwargs):
        try:
            credentials = services.check_again(Actor.for_user(request.user), self.get_object())
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            _report(request, credentials)
        return redirect("plaid_connections")


class CredentialsDelete(OwnedObjectMixin, DeleteView):
    model = PlaidCredentials
    template_name = "plaid_sync/credentials_confirm_delete.html"

    def form_valid(self, form):
        try:
            services.delete_credentials(Actor.for_user(self.request.user), self.object)
        except ValidationError as error:
            messages.error(self.request, " ".join(error.messages))
            return redirect("plaid_connections")
        messages.success(self.request, f"Deleted your {self.object}.")
        return redirect("plaid_connections")


class PlaidLink(OwnedObjectMixin, DetailView):
    """The Link page for one set of keys. GET never calls Plaid. static/js/plaid_link.js posts
    `step=token` for a link token, opens Plaid Link with it, then posts `step=exchange` with
    Link's public token; both answer JSON."""

    model = PlaidCredentials
    template_name = "plaid_sync/link.html"

    def get(self, request, *args, **kwargs):
        response = super().get(request, *args, **kwargs)
        response._csp_config = link_csp()
        return response

    def post(self, request, *args, **kwargs):
        credentials = self.get_object()
        actor = Actor.for_user(request.user)
        step = request.POST.get("step")
        try:
            if step == "token":
                return JsonResponse({"link_token": services.link_token(actor, credentials)})
            if step == "exchange":
                public_token = request.POST.get("public_token", "")
                if not public_token or len(public_token) > PUBLIC_TOKEN_MAX_LENGTH:
                    return _json_error("Plaid Link didn't send a token. Try linking again.")
                result = services.link_item(actor, credentials, public_token)
                _report_link(request, result)
                return JsonResponse({"redirect": reverse("plaid_connections")})
        except ValidationError as error:
            return _json_error(" ".join(error.messages))
        return _json_error("Unknown step.")


class PlaidReconnect(OwnedObjectMixin, DetailView):
    """Link update mode for one item, never remove-and-relink. GET never calls Plaid.
    static/js/plaid_link.js posts `step=token` for an update-mode link token, then
    `step=exchange` once Link succeeds; the public token only shows Link finished (update mode
    keeps the access token, so nothing is exchanged)."""

    model = PlaidItem
    template_name = "plaid_sync/reconnect.html"

    def get_queryset(self):
        return super().get_queryset().select_related("credentials")

    def get(self, request, *args, **kwargs):
        response = super().get(request, *args, **kwargs)
        response._csp_config = link_csp()
        return response

    def post(self, request, *args, **kwargs):
        item = self.get_object()
        actor = Actor.for_user(request.user)
        step = request.POST.get("step")
        try:
            if step == "token":
                return JsonResponse({"link_token": services.reconnect_token(actor, item)})
            if step == "exchange":
                public_token = request.POST.get("public_token", "")
                if not public_token or len(public_token) > PUBLIC_TOKEN_MAX_LENGTH:
                    return _json_error("Plaid Link didn't finish. Try reconnecting again.")
                created, skipped = services.finish_reconnect(actor, item)
                text = f"Reconnected {item}. It syncs next time you open the dashboard."
                if created:
                    text += " " + _accounts_message(item, created, skipped)
                messages.success(request, text)
                return JsonResponse({"redirect": reverse("plaid_connections")})
        except ValidationError as error:
            return _json_error(" ".join(error.messages))
        return _json_error("Unknown step.")


def link_csp():
    """The site's CSP plus Plaid Link's script and frame."""
    policy = {directive: list(sources) for directive, sources in settings.SECURE_CSP.items()}
    policy["script-src"].append(LINK_SCRIPT)
    policy["frame-src"] = [LINK_FRAME]
    return policy


class ItemRefresh(OwnedObjectMixin, DetailView):
    """GET confirms (the Connections page posts here directly), POST loads the item's accounts
    again: for an item whose accounts couldn't be loaded right after linking."""

    model = PlaidItem
    template_name = "plaid_sync/item_confirm_refresh.html"

    def post(self, request, *args, **kwargs):
        item = self.get_object()
        try:
            created, skipped = services.refresh_accounts(Actor.for_user(request.user), item)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, _accounts_message(item, created, skipped))
        return redirect("plaid_connections")


class ItemSync(OwnedObjectMixin, DetailView):
    """GET confirms (the Connections page posts here directly), POST syncs the item's
    transactions now, within SYNC_NOW_SECONDS; a sync that runs out of time resumes next time."""

    model = PlaidItem
    template_name = "plaid_sync/item_confirm_sync.html"

    def post(self, request, *args, **kwargs):
        item = self.get_object()
        result = sync.sync_item(
            Actor.for_user(request.user), item, TimeBudget(sync.SYNC_NOW_SECONDS)
        )
        if result.error:
            messages.error(request, result.summary())
        elif not result.caught_up:
            messages.warning(request, result.summary())
        else:
            messages.success(request, result.summary())
        return redirect("plaid_connections")


@require_POST
def sync_stale(request):
    """The dashboard posts here (htmx, on load) to sync request.user's stale items. Answers a
    short notice when something changed or failed, else nothing."""
    results = sync.sync_stale(
        Actor.for_user(request.user), request.user, TimeBudget(sync.STALE_SYNC_SECONDS)
    )
    shown = [result for result in results if result.changed or result.error]
    return render(request, "plaid_sync/partials/sync_notice.html", {"results": shown})


class ItemDisconnect(OwnedObjectMixin, DeleteView):
    model = PlaidItem
    template_name = "plaid_sync/item_confirm_disconnect.html"

    def form_valid(self, form):
        try:
            services.revoke_item(Actor.for_user(self.request.user), self.object)
        except ValidationError as error:
            messages.error(self.request, " ".join(error.messages))
            return redirect("plaid_connections")
        messages.success(
            self.request, f"Disconnected {self.object}. Its accounts and history stay here."
        )
        return redirect("plaid_connections")


@csrf_exempt
@login_not_required
@require_POST
def webhook(request):
    """Plaid's webhooks (APP_BASE_URL/plaid/webhook/, set on each item at Link). Answers 200
    once verified and handled, and a bare 400 for anything unverified, whatever the reason.
    More than ACCOUNT_RATE_LIMITS["plaid_webhook"] from one address gets a bare 429 before
    anything is read; Plaid sends a webhook again later, and the daily cron syncs regardless."""
    if not ratelimit.allow(request, "plaid_webhook"):
        return HttpResponse(status=429)
    length = request.headers.get("Content-Length", "")
    if length.isdigit() and int(length) > webhooks.MAX_BODY_BYTES:
        return HttpResponseBadRequest()
    try:
        webhooks.receive(request.body, request.headers.get("Plaid-Verification", ""))
    except webhooks.Unverified:
        return HttpResponseBadRequest()
    return HttpResponse()


def _json_error(message):
    return JsonResponse({"errors": [message]}, status=400)


def _report_link(request, result):
    if result.error:
        messages.warning(
            request,
            f"Linked {result.item}, but its accounts didn't load: {result.error} "
            "Use Load accounts to try again.",
        )
    else:
        messages.success(request, _accounts_message(result.item, result.created, result.skipped))


def _accounts_message(item, created, skipped):
    text = f"{item}: {created} new account{pluralize(created)}."
    if skipped:
        text += (
            f" Skipped {skipped} account{pluralize(skipped)} in a currency other than CAD or USD."
        )
    return text


def _report(request, credentials):
    if credentials.status == Status.CONNECTED:
        messages.success(request, STATUS_MESSAGES[Status.CONNECTED])
    elif credentials.status == Status.SANDBOX_ONLY:
        messages.warning(request, STATUS_MESSAGES[Status.SANDBOX_ONLY])
    else:
        messages.error(request, "Plaid rejected these keys. Replace them with your current keys.")
