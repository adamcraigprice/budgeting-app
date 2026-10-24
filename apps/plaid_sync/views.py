from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect
from django.views.generic import DeleteView, DetailView, FormView, TemplateView
from django.views.generic.detail import SingleObjectMixin

from apps.core.audit import Actor
from apps.core.views import OwnedObjectMixin

from . import services
from .forms import KeysForm, ReplaceKeysForm
from .models import Environment, PlaidCredentials, Status

STATUS_MESSAGES = {
    Status.CONNECTED: "Plaid accepted these keys.",
    Status.SANDBOX_ONLY: (
        "Saved, but your Plaid team doesn't have Production access yet. "
        "Check again once Plaid approves it."
    ),
}


class Connections(TemplateView):
    """One card per environment: the saved keys (last 4 only) and their status, or a button
    to connect. The Link task adds linked institutions here."""

    template_name = "plaid_sync/connections.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        saved = {
            c.environment: c
            for c in PlaidCredentials.objects.for_user(self.request.user).prefetch_related("items")
        }
        context["environments"] = [
            {"value": value, "label": label, "credentials": saved.get(value)}
            for value, label in Environment.choices
        ]
        return context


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


def _report(request, credentials):
    if credentials.status == Status.CONNECTED:
        messages.success(request, STATUS_MESSAGES[Status.CONNECTED])
    elif credentials.status == Status.SANDBOX_ONLY:
        messages.warning(request, STATUS_MESSAGES[Status.SANDBOX_ONLY])
    else:
        messages.error(request, "Plaid rejected these keys. Replace them with your current keys.")
