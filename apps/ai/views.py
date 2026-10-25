import math
from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.template.defaultfilters import pluralize
from django.urls import reverse
from django.utils import timezone
from django.views import View
from django.views.decorators.http import require_POST
from django.views.generic import DeleteView, DetailView, FormView, TemplateView
from django.views.generic.detail import SingleObjectMixin

from apps.core.audit import Actor
from apps.core.timebudget import TimeBudget
from apps.core.views import OwnedObjectMixin
from apps.imports.models import ImportGroup
from apps.transactions import services as transaction_services
from apps.transactions.models import MerchantAlias

from . import chat, data_rules, gateway, proposals, routing, scanner, services, suggestions
from .forms import KeyForm, ModelsForm, TokenCapForm
from .models import (
    AIProposal,
    Conversation,
    CredentialStatus,
    LLMCallLog,
    LLMCredential,
    ProposalBundle,
    ProposalStatus,
    Provider,
    Suggestion,
)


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


ACTIVITY_ROWS = 50
# The activity page's filters: key -> (label, tasks).
ACTIVITY_FILTERS = {
    "": ("All", ()),
    "chat": ("Chat", ("chat",)),
    "suggestions": ("Suggestions", ("categorize", "merchant_names")),
}


class AIActivity(TemplateView):
    """This month's token use against the user's limit, the limit form, and the user's recent
    AI calls: task, provider, model, status, tokens, and for blocked calls the pattern types
    only (never what matched, and never the payload)."""

    template_name = "ai/activity.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        current = services.settings_for(user)
        logs = LLMCallLog.objects.for_user(user)
        task = self.request.GET.get("task", "")
        if task and task in ACTIVITY_FILTERS:
            logs = logs.filter(task__in=ACTIVITY_FILTERS[task][1])
        else:
            task = ""
        logs = logs[:ACTIVITY_ROWS]
        used = gateway.tokens_this_month(user)
        base = reverse("ai_activity")
        context.update(
            task=task,
            filters=[
                (key, label, f"{base}?task={key}" if key else base)
                for key, (label, _tasks) in ACTIVITY_FILTERS.items()
            ],
            settings=current,
            used=used,
            used_display=f"{used:,}",
            cap=current.monthly_token_cap,
            cap_display=f"{current.monthly_token_cap:,}",
            cap_form=kwargs.get("cap_form")
            or TokenCapForm(initial={"monthly_token_cap": current.monthly_token_cap}),
            calls=[
                {
                    "log": log,
                    "task_label": getattr(routing.TASKS_BY_KEY.get(log.task), "label", log.task),
                    "model_label": routing.model_label(log.provider, log.model),
                    "blocked": [scanner.LABELS.get(k, k) for k in log.blocked_kind_list],
                    "tokens": f"{log.tokens_in + log.tokens_out:,}",
                }
                for log in logs
            ],
        )
        return context


class AITokenCap(View):
    """POST a new monthly token limit for request.user."""

    def post(self, request):
        form = TokenCapForm(request.POST)
        if form.is_valid():
            services.set_token_cap(
                Actor.for_user(request.user), form.cleaned_data["monthly_token_cap"]
            )
            messages.success(request, "Saved your monthly AI limit.")
            return redirect("ai_activity")
        page = AIActivity(request=request, kwargs={})
        return page.render_to_response(page.get_context_data(cap_form=form))


# --- AI suggestions ---


class SuggestionList(TemplateView):
    """request.user's pending AI suggestions for saved transactions (accept, dismiss, accept
    all) and the merchant names they've accepted. The page asks the AI about queued rows on
    load (htmx, `SuggestionRun`)."""

    template_name = "ai/suggestions.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        context.update(
            suggestions=list(suggestions.pending(user)),
            aliases=MerchantAlias.objects.for_user(user),
            ai_enabled=suggestions.is_ready(user),
            queued=suggestions.queued_count(user),
        )
        return context


# While the suggestions page, a review or the transactions list is open, a run that a rate
# limit or a provider outage stopped tries again by itself: when the limit resets, or after
# RETRY_SECONDS when the provider didn't say.
RETRY_SECONDS = 60
MIN_POLL_SECONDS = 2


def _done(request):
    try:
        return max(0, int(request.POST.get("done", 0)))
    except (TypeError, ValueError):
        return 0


def limit_notice(result, done, total, resume_at):
    """ "Groq's rate limit is used up for this minute. 120 of 340 rows done; carrying on at
    10:32 a.m." """
    used_up = gateway.limit_used_up(result.provider_label, result.resets_at)
    when = gateway.local_time(resume_at)
    return f"{used_up} {done} of {total} row{pluralize(total)} done; " + gateway.sentence(
        f"carrying on at {when}"
    )


@require_POST
def suggestion_run(request):
    """Asks the AI about request.user's queued rows for a few seconds (htmx, on page load): the
    rows of one review (`group`, which must be theirs) or their saved transactions. Answers a
    short notice with a progress bar (`done`, posted back each round, of done plus what's still
    queued), another trigger while rows remain and the run made progress, and, after a rate
    limit or a provider outage, a delayed trigger for when it should be free again."""
    group = None
    if request.POST.get("group"):
        try:
            group = ImportGroup.objects.for_user(request.user).get(pk=request.POST["group"])
        except (ImportGroup.DoesNotExist, ValidationError):
            raise Http404 from None
    result = suggestions.run(
        request.user,
        TimeBudget(suggestions.PAGE_SECONDS),
        group=group,
        saved=group is None,
    )
    done = _done(request) + result.checked
    total = done + suggestions.queued_count(request.user, group)
    context = {
        "result": result,
        "group": group,
        "done": done,
        "total": total,
        "again": result.remaining and not result.error and result.checked > 0,
        "poll_seconds": 0,
    }
    if result.retry and result.remaining:
        now = timezone.now()
        resume_at = result.resets_at or now + timedelta(seconds=RETRY_SECONDS)
        seconds = max(MIN_POLL_SECONDS, math.ceil((resume_at - now).total_seconds()) + 1)
        resume_at = now + timedelta(seconds=seconds)
        context.update(poll_seconds=seconds, poll_at=gateway.local_time(resume_at))
        if result.rate_limited:
            context["limit_notice"] = limit_notice(result, done, total, resume_at)
    return render(request, "ai/partials/suggestion_notice.html", context)


class SuggestionAccept(OwnedObjectMixin, DetailView):
    """GET confirms; POST applies the suggestion to its transaction."""

    model = Suggestion
    template_name = "ai/suggestion_confirm_accept.html"

    def get_queryset(self):
        return super().get_queryset().select_related("transaction", "category")

    def post(self, request, *args, **kwargs):
        try:
            row = suggestions.accept(Actor.for_user(request.user), self.get_object())
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, f"Accepted the AI's suggestion for {row.merchant_name}.")
        return redirect("ai_suggestions")


class SuggestionDismiss(OwnedObjectMixin, DetailView):
    model = Suggestion
    template_name = "ai/suggestion_confirm_dismiss.html"

    def get_queryset(self):
        return super().get_queryset().select_related("transaction", "category")

    def post(self, request, *args, **kwargs):
        try:
            suggestions.dismiss(Actor.for_user(request.user), self.get_object())
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, "Dismissed the suggestion.")
        return redirect("ai_suggestions")


class SuggestionAcceptAll(TemplateView):
    template_name = "ai/suggestion_confirm_accept_all.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["count"] = suggestions.pending(self.request.user).count()
        return context

    def post(self, request, *args, **kwargs):
        count = suggestions.accept_all(Actor.for_user(request.user), request.user)
        messages.success(request, f"Accepted {count} suggestion{pluralize(count)}.")
        return redirect("ai_suggestions")


class AliasDelete(OwnedObjectMixin, DetailView):
    model = MerchantAlias
    template_name = "ai/alias_confirm_delete.html"

    def post(self, request, *args, **kwargs):
        alias = self.get_object()
        transaction_services.delete_alias(Actor.for_user(request.user), alias)
        messages.success(request, f"Later rows won't be renamed to {alias.name}.")
        return redirect("ai_suggestions")


# --- Chat ---

# Chats listed beside the conversation.
CHAT_LIST = 30
EXAMPLE_QUESTIONS = (
    "How much did I spend on dining this month?",
    "Am I over any budgets this week?",
    "What's my net worth, and how is it split?",
    "How do my income and expenses compare over the last 3 months?",
    "Set my dining budget to $250 a month.",
    "Tighten my budget this week.",
)


def _chat_context(request, conversation, text="", error=""):
    user = request.user
    current = services.settings_for(user)
    action = (
        reverse("ai_chat_conversation", kwargs={"pk": conversation.pk})
        if conversation
        else reverse("ai_chat")
    )
    proposals.expire_stale(user)
    chat_messages = []
    if conversation:
        chat_messages = list(conversation.messages.prefetch_related("bundles__proposals"))
        for message in chat_messages:
            message.shown_bundles = [proposals.present_bundle(b) for b in message.bundles.all()]
    return {
        "conversation": conversation,
        "chat_messages": chat_messages,
        "pending_proposals": AIProposal.objects.for_user(user)
        .filter(status=ProposalStatus.PENDING)
        .count(),
        "conversations": Conversation.objects.for_user(user)[:CHAT_LIST],
        "action": action,
        "text": text,
        "error": error,
        "ai_enabled": current.enabled,
        "max_question": chat.MAX_QUESTION,
        "examples": EXAMPLE_QUESTIONS,
        "investment_note": chat.INVESTMENT_NOTE,
    }


class _ChatView(View):
    """GET shows the chat; POST asks a question in it (htmx answers the chat panel only)."""

    def get_conversation(self):
        return None

    def get(self, request, *args, **kwargs):
        context = _chat_context(request, self.get_conversation())
        return render(request, "ai/chat.html", context)

    def post(self, request, *args, **kwargs):
        conversation = self.get_conversation()
        text = request.POST.get("message", "")
        try:
            turn = chat.ask(request.user, conversation, text, TimeBudget(chat.TURN_SECONDS))
        except ValidationError as error:
            context = _chat_context(request, conversation, text, " ".join(error.messages))
        except chat.ChatError as error:
            context = _chat_context(request, conversation, text, error.message)
        else:
            if not request.htmx:
                return redirect(turn.conversation)
            context = _chat_context(request, turn.conversation)
        if not request.htmx:
            return render(request, "ai/chat.html", context)
        response = render(request, "ai/partials/chat_panel.html", context)
        if conversation is None and context["conversation"] is not None:
            response["HX-Push-Url"] = context["conversation"].get_absolute_url()
        return response


class ChatPage(_ChatView):
    """A new chat; its first question creates the conversation."""


class ChatConversation(OwnedObjectMixin, SingleObjectMixin, _ChatView):
    """One of request.user's chats (404 for anyone else's)."""

    model = Conversation

    def get_conversation(self):
        return self.get_object()


class ChatDelete(OwnedObjectMixin, DetailView):
    """GET confirms; POST deletes the chat and its messages."""

    model = Conversation
    template_name = "ai/chat_confirm_delete.html"

    def post(self, request, *args, **kwargs):
        chat.delete_conversation(Actor.for_user(request.user), self.get_object())
        messages.success(request, "Deleted the chat.")
        return redirect("ai_chat")


# --- Proposals ---

# Decided proposals listed under the pending ones.
DECIDED_LIST = 50


def _after_decision(request, proposal):
    """Back to the chat the proposal came from when the form was in the chat, else its page."""
    if request.POST.get("back") == "chat" and proposal.conversation_id:
        return redirect(proposal.conversation)
    return redirect(proposal)


class ProposalList(TemplateView):
    """request.user's proposal bundles: those with proposals waiting first (checked against
    today's data), then the decided ones."""

    template_name = "ai/proposals.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        proposals.expire_stale(user)
        mine = ProposalBundle.objects.for_user(user).prefetch_related("proposals")
        waiting = mine.filter(proposals__status=ProposalStatus.PENDING).distinct()
        context["pending"] = [proposals.present_bundle(b) for b in waiting]
        context["decided"] = [
            proposals.present_bundle(b)
            for b in mine.exclude(pk__in=waiting.values("pk")).order_by("-created_at")[
                :DECIDED_LIST
            ]
        ]
        context["expiry_days"] = proposals.EXPIRY_DAYS
        return context


class ProposalBundleDetail(OwnedObjectMixin, DetailView):
    """GET reviews one bundle against today's data with its effect on projected savings;
    POST confirms or rejects every proposal in it that's still waiting."""

    model = ProposalBundle
    template_name = "ai/proposal_bundle.html"
    context_object_name = "bundle"

    def get_object(self, queryset=None):
        proposals.expire_stale(self.request.user)
        return proposals.present_bundle(super().get_object(queryset))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["expiry_days"] = proposals.EXPIRY_DAYS
        return context

    def post(self, request, *args, **kwargs):
        bundle = self.get_object()
        decision = request.POST.get("decision")
        try:
            if decision == "confirm":
                done = proposals.confirm_bundle(request.user, bundle)
                messages.success(
                    request,
                    "Done: " + "; ".join(p.shown_summary for p in bundle.shown if p in done) + ".",
                )
            elif decision == "reject":
                proposals.reject_bundle(request.user, bundle)
                messages.success(request, "Rejected. Nothing changed.")
            else:
                messages.error(request, "Choose Confirm or Reject.")
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        if request.POST.get("back") == "chat" and bundle.conversation_id:
            return redirect(bundle.conversation)
        return redirect(bundle)


class ProposalDetail(OwnedObjectMixin, DetailView):
    """GET reviews one proposal against today's data; POST confirms or rejects it."""

    model = AIProposal
    template_name = "ai/proposal.html"

    def get_object(self, queryset=None):
        proposals.expire_stale(self.request.user)
        return proposals.present(super().get_object(queryset))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["expiry_days"] = proposals.EXPIRY_DAYS
        return context

    def post(self, request, *args, **kwargs):
        proposal = self.get_object()
        decision = request.POST.get("decision")
        try:
            if decision == "confirm":
                proposals.confirm(request.user, proposal)
                messages.success(request, f"Done: {proposal.shown_summary}.")
            elif decision == "reject":
                proposals.reject(request.user, proposal)
                messages.success(request, "Rejected the proposal. Nothing changed.")
            else:
                messages.error(request, "Choose Confirm or Reject.")
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        return _after_decision(request, proposal)


class ProposalTweak(OwnedObjectMixin, SingleObjectMixin, FormView):
    """The app's own form for a pending proposal's object, filled with the AI's values;
    saving keeps it pending until the user confirms."""

    model = AIProposal
    template_name = "ai/proposal_tweak.html"

    def dispatch(self, request, *args, **kwargs):
        self.object = self.get_object()
        if self.object.status != ProposalStatus.PENDING:
            messages.error(request, "Only a pending proposal can be tweaked.")
            return redirect(self.object)
        try:
            proposals.tweak_form(self.object)
        except proposals.ProposalError as error:
            messages.error(request, error.message)
            return redirect(self.object)
        return super().dispatch(request, *args, **kwargs)

    def get_form(self, form_class=None):
        data = self.request.POST if self.request.method == "POST" else None
        return proposals.tweak_form(self.object, data)

    def form_valid(self, form):
        try:
            proposals.tweak(self.request.user, self.object, form)
        except proposals.ProposalError as error:
            form.add_error(None, error.message)
            return self.form_invalid(form)
        except ValidationError as error:
            form.add_error(None, " ".join(error.messages))
            return self.form_invalid(form)
        messages.success(self.request, "Saved your changes. Confirm the proposal to apply it.")
        return redirect(self.object)
