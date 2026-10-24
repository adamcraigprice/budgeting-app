from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect
from django.views import View
from django.views.generic import DeleteView, FormView, TemplateView
from django.views.generic.detail import SingleObjectMixin

from apps.core.audit import Actor
from apps.core.views import OwnedObjectMixin

from . import data_rules, routing, services
from .forms import KeyForm, ModelsForm
from .models import CredentialStatus, LLMCredential, Provider


def _provider_context(provider):
    return {
        "provider": provider,
        "provider_label": Provider(provider).label,
        "guide_template": f"ai/partials/guide_{provider}.html",
    }


class AISettingsPage(TemplateView):
    """The toggle, what the AI may and may never see, the user's keys per provider with setup
    guides, and the model each task uses."""

    template_name = "ai/settings.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        current = services.settings_for(user)
        saved = {c.provider: c for c in LLMCredential.objects.for_user(user)}
        connected = [p for p, c in saved.items() if c.status == CredentialStatus.CONNECTED]
        context.update(
            settings=current,
            allowed=data_rules.ALLOWED,
            never=data_rules.NEVER,
            no_training=data_rules.NO_TRAINING,
            providers=[
                {**_provider_context(value), "credential": saved.get(value)}
                for value in Provider.values
            ],
            has_key=bool(connected),
            default_has_key=current.provider in connected,
            tasks=[
                {
                    "label": task.label,
                    "provider_label": Provider(provider).label,
                    "model_label": routing.model_label(provider, model_id),
                    "picked": task.key in current.task_models,
                }
                for task in routing.TASKS
                for provider, model_id in [current.model_for(task.key)]
            ],
        )
        return context


class AIToggle(View):
    """POST `enabled=on` or `off`. Only ever changes request.user's settings."""

    def post(self, request):
        enabled = request.POST.get("enabled") == "on"
        try:
            services.set_enabled(Actor.for_user(request.user), enabled)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, "AI is on." if enabled else "AI is off.")
        return redirect("ai_settings")


class AIModels(FormView):
    form_class = ModelsForm
    template_name = "ai/models_form.html"

    def dispatch(self, request, *args, **kwargs):
        self.connected = services.connected_providers(request.user)
        if not self.connected:
            messages.error(request, "Add a key first: models are offered from your own keys.")
            return redirect("ai_settings")
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "connected": self.connected}

    def get_initial(self):
        current = services.settings_for(self.request.user)
        initial = {f"task_{task}": value for task, value in current.task_models.items()}
        provider = current.provider if current.provider in self.connected else self.connected[0]
        return {**initial, "provider": provider}

    def form_valid(self, form):
        try:
            services.set_models(
                Actor.for_user(self.request.user),
                form.cleaned_data["provider"],
                form.task_models(),
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Saved your model choices.")
        return redirect("ai_settings")


class KeyCreate(FormView):
    form_class = KeyForm
    template_name = "ai/key_form.html"

    def dispatch(self, request, *args, **kwargs):
        if kwargs["provider"] not in Provider.values:
            raise Http404
        self.provider = Provider(kwargs["provider"])
        existing = LLMCredential.objects.for_user(request.user).filter(provider=self.provider)
        if existing.exists():
            return redirect("ai_key_replace", pk=existing.get().pk)
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "provider": self.provider}

    def get_context_data(self, **kwargs):
        return super().get_context_data(**_provider_context(self.provider), **kwargs)

    def form_valid(self, form):
        try:
            services.connect_key(
                Actor.for_user(self.request.user),
                self.provider,
                form.cleaned_data["api_key"],
                form.cleaned_data.get("account_id", ""),
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, f"{self.provider.label} accepted this key.")
        return redirect("ai_settings")


class KeyReplace(OwnedObjectMixin, SingleObjectMixin, FormView):
    model = LLMCredential
    form_class = KeyForm
    template_name = "ai/key_form.html"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "provider": self.object.provider}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(_provider_context(self.object.provider))
        return context

    def form_valid(self, form):
        try:
            services.replace_key(
                Actor.for_user(self.request.user),
                self.object,
                form.cleaned_data["api_key"],
                form.cleaned_data.get("account_id", ""),
            )
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        label = Provider(self.object.provider).label
        messages.success(self.request, f"{label} accepted the new key.")
        return redirect("ai_settings")


class KeyDelete(OwnedObjectMixin, DeleteView):
    model = LLMCredential
    template_name = "ai/key_confirm_delete.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        current = services.settings_for(self.request.user)
        context["turns_ai_off"] = current.enabled and current.provider == self.object.provider
        return context

    def form_valid(self, form):
        was_enabled = services.settings_for(self.request.user).enabled
        current = services.delete_key(Actor.for_user(self.request.user), self.object)
        text = f"Deleted your {self.object}."
        if was_enabled and not current.enabled:
            text += " AI is off until you turn it on with another provider's key."
        messages.success(self.request, text)
        return redirect("ai_settings")
