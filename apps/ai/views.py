import math
import uuid
from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404, JsonResponse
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
from apps.transactions import transfers
from apps.transactions.models import MerchantAlias

from . import (
    apphelp,
    chat,
    connections,
    data_rules,
    gateway,
    health,
    proposals,
    routing,
    scanner,
    services,
    setup,
    suggestions,
    toolsets,
)
from .forms import ConnectForm, KeyForm, TaskModelsForm, TokenCapForm
from .models import (
    AIProposal,
    CallStatus,
    ChatMessage,
    ChatRole,
    Conversation,
    ConversationKind,
    LLMCallLog,
    LLMCredential,
    PendingTurn,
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
    """The user's AI keys first (which one is in use, what each runs, a button to switch, and
    one to add another), then the models, then what the AI may and may never see."""

    template_name = "ai/settings.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        found = connections.overview(user)
        context.update(
            overview=found,
            settings=found.settings,
            allowed=data_rules.ALLOWED,
            never=data_rules.NEVER,
            no_training=data_rules.NO_TRAINING,
            fallback=_fallback_context(user, found.settings, found.connected),
            trouble=health.trouble(user, found.settings),
        )
        return context


def _fallback_context(user, current, connected):
    """What the settings page says about the daily-limit fallback (decisions.md, "Provider
    fallback on a daily limit"): which provider takes over, or the key that would let one, and
    the last answer today when the fallback gave it. None for a provider with no fallback."""
    other = routing.FALLBACKS.get(current.provider)
    if other is None:
        return None
    latest = (
        LLMCallLog.objects.for_user(user)
        .filter(status=CallStatus.OK, created_at__date=timezone.localdate())
        .first()
    )
    return {
        "provider_label": Provider(current.provider).label,
        "other": other,
        "other_label": Provider(other).label,
        "ready": other in connected,
        "answered": latest if latest is not None and latest.fallback_from else None,
    }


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


class AIUse(View):
    """POST `provider`: makes that saved key the one the AI uses, and turns AI on (the button
    says so). Only ever changes request.user's settings."""

    def post(self, request):
        provider = request.POST.get("provider", "")
        if provider not in Provider.values:
            raise Http404
        try:
            services.use_provider(Actor.for_user(request.user), provider)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, _now_using(request.user, provider))
        return redirect("ai_settings")


def _now_using(user, provider):
    """What switching to a key did: the model that answers now, and the tasks that stay on a
    model the user picked."""
    found = connections.overview(user)
    label = Provider(provider).label
    text = f"The AI now uses your {label} key, with {routing.model_label(*_automatic_chat(found))}."
    if found.picks:
        kept = connections.listed(f"{p['label']} ({p['model']})" for p in found.picks)
        text += f" Your own picks stay: {kept}. Change them under Advanced."
    return text


def _automatic_chat(found):
    return connections.automatic(found.settings, found.connected)["chat"]


class AIModels(FormView):
    """Advanced: a model for each task. Left alone, every task uses the best model of the key
    in use; `reset` puts them all back to that."""

    form_class = TaskModelsForm
    template_name = "ai/models_form.html"

    def dispatch(self, request, *args, **kwargs):
        self.found = connections.overview(request.user)
        if not self.found.connected:
            messages.error(request, "Add a key first: models are offered from your own keys.")
            return redirect("ai_settings")
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {
            **super().get_form_kwargs(),
            "connected": self.found.connected,
            "automatic": connections.automatic(self.found.settings, self.found.connected),
        }

    def get_initial(self):
        return {f"task_{task}": value for task, value in self.found.settings.task_models.items()}

    def get_context_data(self, **kwargs):
        return super().get_context_data(overview=self.found, **kwargs)

    def post(self, request, *args, **kwargs):
        if "reset" in request.POST:
            services.set_task_models(Actor.for_user(request.user), {})
            messages.success(request, "Every task uses the best model of your key again.")
            return redirect("ai_settings")
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        try:
            services.set_task_models(Actor.for_user(self.request.user), form.task_models())
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, "Saved your model choices.")
        return redirect("ai_settings")


def _guides():
    """Every provider's setup guide, each with the ai_connect.js getter that shows it only
    while that provider is picked ("showOpencodeGo" for opencode_go)."""
    return [
        {
            **_provider_context(value),
            "show": "show" + "".join(word.capitalize() for word in value.split("_")),
        }
        for value in Provider.values
    ]


class KeyConnect(FormView):
    """Connect your AI: one page with a dropdown of the providers the user has no key for
    yet, then that provider's key. `/ai/keys/new/<provider>/` opens it with the provider
    picked (or the saved key's Replace page when there is one)."""

    form_class = ConnectForm
    template_name = "ai/key_connect.html"

    def dispatch(self, request, *args, **kwargs):
        saved = dict(LLMCredential.objects.for_user(request.user).values_list("provider", "pk"))
        self.picked = kwargs.get("provider", "")
        if self.picked:
            if self.picked not in Provider.values:
                raise Http404
            if self.picked in saved:
                return redirect("ai_key_replace", pk=saved[self.picked])
        self.available = [p for p in Provider.values if p not in saved]
        if not self.available:
            messages.info(request, "Every AI provider already has a key. Replace one instead.")
            return redirect("ai_settings")
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "available": self.available}

    def get_initial(self):
        return {"provider": self.picked or self.available[0]}

    def get_context_data(self, **kwargs):
        current = services.settings_for(self.request.user)
        connected = services.connected_models(self.request.user)
        return super().get_context_data(
            guides=_guides(),
            # The key the AI uses now, when it works: the second button keeps it.
            using=current.get_provider_display()
            if current.enabled and current.provider in connected
            else "",
            enabled=current.enabled,
            allowed=data_rules.ALLOWED,
            never=data_rules.NEVER,
            no_training=data_rules.NO_TRAINING,
            **kwargs,
        )

    def form_valid(self, form):
        """Saves the key; `use=now` (the first button, "Connect and use it") also makes it the
        one the AI uses and turns AI on. Anything else only saves it."""
        provider = Provider(form.cleaned_data["provider"])
        actor = Actor.for_user(self.request.user)
        try:
            credential = services.connect_key(
                actor,
                provider,
                form.cleaned_data["api_key"],
                form.cleaned_data.get("account_id", ""),
            )
            if self.request.POST.get("use") == "now":
                services.use_provider(actor, provider)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        text = f"{provider.label} accepted this key."
        if self.request.POST.get("use") == "now":
            text += f" {_now_using(self.request.user, provider)}"
        messages.success(self.request, text)
        _warn_no_models(self.request, credential)
        return redirect("ai_settings")


def _warn_no_models(request, credential):
    """Says so when the key's own list has none of the models the app uses."""
    if credential.offered_models == []:
        label = Provider(credential.provider).label
        messages.warning(
            request,
            f"None of the models Copia uses are in this key's list, so answers may fail. Check "
            f"what your {label} plan includes.",
        )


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
            credential = services.replace_key(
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
        _warn_no_models(self.request, credential)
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
ASKED_ROWS = 10  # questions listed there with what their answers looked at
ACTIVITY_FILTERS = {
    "": ("All", ()),
    "chat": ("Chat", ("chat",)),
    "suggestions": ("Suggestions", ("categorize", "merchant_names")),
}


def _asked(user):
    """The user's last questions the AI answered, each with what its answer looked at, so the
    page says what kinds of things were sent (the call log keeps no text on purpose)."""
    latest = ChatMessage.objects.for_user(user).select_related("conversation")
    found, answers = [], {}  # answers: per chat, the one whose question comes next
    for message in latest.order_by("-created_at")[: ASKED_ROWS * 4]:
        if message.role == ChatRole.ASSISTANT:
            answers[message.conversation_id] = message
            continue
        answer = answers.pop(message.conversation_id, None)
        if answer is not None and not answer.by_app:
            _present_sources(answer, message.content)
            found.append({"question": message.content, "answer": answer})
    return found[:ASKED_ROWS]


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
        asked = _asked(user) if task in ("", "chat") else []
        base = reverse("ai_activity")
        context.update(
            task=task,
            filters=[
                (key, label, f"{base}?task={key}" if key else base)
                for key, (label, _tasks) in ACTIVITY_FILTERS.items()
            ],
            settings=current,
            asked=asked,
            usage=health.usage(user, current),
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
            transfer_count=len(transfers.possible(user)),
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
        context["count"] = suggestions.pending_count(self.request.user)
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
    "How do I link my bank?",
)


# A waiting turn another request holds is checked again after this many seconds.
BUSY_POLL_SECONDS = 5
# Shown for a turn that carries on in a new request without a rate limit holding it.
PENDING_NOTE = "It took longer than one request allows, so it carries on in another."


def _present_pending(pending, busy=False, dock=False):
    """A waiting turn as the chat panel shows it: why, about how long, and when the page
    resumes it by itself (htmx `load delay:Ns`). `url` is where its forms post: the docked
    panel's own route, so the answer comes back as the panel."""
    if pending is None:
        return None
    seconds = max(0, math.ceil((pending.resume_at - timezone.now()).total_seconds()))
    poll = BUSY_POLL_SECONDS if busy else (seconds + 1 if seconds else 0)
    return {
        "obj": pending,
        "url": reverse("ai_panel_turn" if dock else "ai_chat_turn", kwargs={"pk": pending.pk}),
        "seconds": seconds,
        "words": chat.wait_words(seconds),
        "reason": pending.reason,
        "poll_seconds": poll,
        "kept": gateway.sentence(
            "Your question is kept and carries on by itself"
            + (f" at {gateway.local_time(pending.resume_at)}" if seconds else "")
        ),
    }


def _opened_from(request):
    """The page the chat was opened from (`?from=` on a GET, the form's `page` on a POST),
    when it's one that picks a toolset."""
    page = request.POST.get("page") if request.method == "POST" else request.GET.get("from")
    return page if page in toolsets.PAGES else None


def _chats(user):
    """request.user's chats, without the setup chat (it has its own page)."""
    return Conversation.objects.for_user(user).filter(kind=ConversationKind.CHAT)


def _chat_context(request, conversation, text="", error="", busy=False, dock=False):
    """What the chat panel shows. `dock`: the assistant panel on another page, whose forms
    post to `/ai/panel/` (the chat it's in is kept in the session, not in the URL)."""
    user = request.user
    current = services.settings_for(user)
    page = _opened_from(request)
    full_page = conversation.get_absolute_url() if conversation else reverse("ai_chat")
    if dock:
        action = reverse("ai_panel")
        if not conversation and page:
            full_page += f"?from={page}"
    else:
        action = full_page
    proposals.expire_stale(user)
    chat_messages = []
    if conversation:
        chat_messages = list(conversation.messages.prefetch_related("bundles__proposals"))
        question = ""
        for message in chat_messages:
            message.shown_bundles = [proposals.present_bundle(b) for b in message.bundles.all()]
            if message.role == ChatRole.USER:
                question = message.content
            else:
                _present_sources(message, question)
    pending = chat.pending_for(user, conversation) if current.enabled else None
    trouble = health.trouble(user, current)
    stopped = trouble is not None and trouble.stops
    can_ask = current.enabled and not pending and not stopped
    return {
        "conversation": conversation,
        "chat_messages": chat_messages,
        "pending": _present_pending(pending, busy, dock),
        "pending_note": PENDING_NOTE,
        # The page's key for this request's waits (`ChatWait`): the waiting turn's, or new.
        "wait_key": str(pending.pk) if pending else str(uuid.uuid4()),
        "pending_proposals": AIProposal.objects.for_user(user)
        .filter(status=ProposalStatus.PENDING)
        .count(),
        "conversations": _chats(user)[:CHAT_LIST],
        "action": action,
        "text": text,
        "error": error,
        "trouble": trouble,
        "ai_enabled": current.enabled,
        "answering": connections.answering(user, current),
        "max_question": chat.MAX_QUESTION,
        "page": page,
        "examples": EXAMPLE_QUESTIONS,
        "dock": dock,
        "full_page": full_page,
        "starters": toolsets.starters_for(page) if dock else (),
        "follow_ups": _follow_ups(conversation, chat_messages) if can_ask else (),
        # The app answered the last question by itself: it can still go to the AI.
        "ask_ai": chat_messages[-2].content
        if can_ask and len(chat_messages) > 1 and chat_messages[-1].by_app
        else "",
        "investment_note": chat.INVESTMENT_NOTE,
    }


def _explained(user, error):
    """What to say about a turn with no answer (a `ChatError`) and the button that puts it
    right, if the user can."""
    trouble = health.trouble(user) if error.fixable else None
    return (trouble.text if trouble and trouble.stops else error.message), trouble


def _present_sources(answer, question):
    """What the page says an answer is from: `looked_at` ({"label", "url"}; its proposals show
    as cards instead) and `help_links`, the buttons for the app pages it's about."""
    named = [used if isinstance(used, dict) else {"label": used} for used in answer.tools_used]
    topics = [used for used in named if "links" in used]
    answer.looked_at = [
        used for used in named if used not in topics and used["label"] != chat.PROPOSAL_LABEL
    ]
    if topics:
        label = topics[0]["label"] if len(topics) == 1 else chat.TOOL_LABELS["get_app_help"]
        answer.looked_at.append({"label": label})
    if answer.by_app:
        answer.help_links = [link for topic in topics for link in topic["links"]]
    else:
        answer.help_links = apphelp.buttons(topics, question, answer.content)


def _follow_ups(conversation, chat_messages):
    """What to ask after the chat's last answer. Nothing while one of its proposals waits (the
    decision comes first), or in the setup chat, whose topics say what's next."""
    if not chat_messages or conversation.kind != ConversationKind.CHAT:
        return ()
    last = chat_messages[-1]
    if last.role != ChatRole.ASSISTANT or any(bundle.waiting for bundle in last.shown_bundles):
        return ()
    # A saved label is the tool's, then what it read ("Spending, December 2026").
    names = {label: name for name, label in chat.TOOL_LABELS.items()}
    used = [label["label"] if isinstance(label, dict) else label for label in last.tools_used]
    tools = [names.get(label.partition(", ")[0]) for label in used if label != chat.ANY_ROWS]
    asked = [message.content for message in chat_messages if message.role == ChatRole.USER]
    return toolsets.follow_ups(tools, asked)


def _wait_key(request):
    """The page's key for this request (a UUID it posted), or a fresh one."""
    try:
        return str(uuid.UUID(request.POST.get("turn", "")))
    except ValueError:
        return str(uuid.uuid4())


def _setup_context(request, conversation):
    """What the setup page shows besides the chat: its topics with their status, and the
    open topic."""
    user = request.user
    state = setup.State.load(conversation) if conversation else setup.State()
    return {
        "setup_started": conversation is not None,
        "setup_topics": setup.status(user, state),
        "setup_topic": setup.current_topic(conversation),
    }


def _full_page(request, context):
    """The whole chat page, or the setup page for the setup chat."""
    conversation = context["conversation"]
    if conversation is not None and conversation.kind == ConversationKind.SETUP:
        context |= _setup_context(request, conversation)
        return render(request, "ai/setup.html", context)
    return render(request, "ai/chat.html", context)


def _chat_response(request, before, context):
    """The chat panel for htmx (pushing the chat's URL when this request started it on the
    chat page; the docked panel leaves the page's URL alone), with the page's title and list of
    chats swapped in too, else the whole page."""
    if not request.htmx:
        return _full_page(request, context)
    conversation = context["conversation"]
    if conversation is not None:
        context["new_count"] = True  # an answer may have proposed something
        context["around"] = not context["dock"] and conversation.kind == ConversationKind.CHAT
    response = render(request, "ai/partials/chat_panel.html", context)
    if before is None and conversation is not None and not context["dock"]:
        response["HX-Push-Url"] = conversation.get_absolute_url()
    return response


def _after_turn(request, before, found, dock=False):
    """After a question or a resume: the answered chat, or the turn waiting in it."""
    if not request.htmx:
        return redirect(found.conversation or "ai_chat")
    busy = isinstance(found, chat.Waiting) and found.busy
    context = _chat_context(request, found.conversation, busy=busy, dock=dock)
    return _chat_response(request, before, context)


class _ChatView(View):
    """GET shows the chat; POST asks a question in it (htmx answers the chat panel only)."""

    dock = False

    def get_conversation(self):
        return None

    def keep(self, conversation):
        """Called with the chat a question or a resume ended in."""

    def get(self, request, *args, **kwargs):
        # A one-tap question (`{% ask %}`) followed without JS arrives typed in, not asked.
        text = request.GET.get("ask", "")[: chat.MAX_QUESTION]
        context = _chat_context(request, self.get_conversation(), text)
        return _full_page(request, context)

    def post(self, request, *args, **kwargs):
        conversation = self.get_conversation()
        text = request.POST.get("message", "")
        user = request.user
        fix = None
        on_wait = chat.wait_notifier(user, _wait_key(request))
        try:
            found = chat.ask(
                user,
                conversation,
                text,
                TimeBudget(chat.TURN_SECONDS),
                None,
                on_wait,
                page=_opened_from(request),
                instant=request.POST.get("ai") != "1",
            )
        except chat.KeyPasted as error:
            message, text = " ".join(error.messages), ""  # never shown again
            fix = {"label": "Open AI settings", "url": reverse("ai_settings")}
        except ValidationError as error:
            message = " ".join(error.messages)
        except chat.ChatError as error:
            message, fix = _explained(user, error)
        else:
            self.keep(found.conversation)
            return _after_turn(request, conversation, found, self.dock)
        context = _chat_context(request, conversation, text, message, dock=self.dock)
        context["fix"] = fix
        return _chat_response(request, conversation, context)


class ChatPage(_ChatView):
    """A new chat; its first question creates the conversation."""


class ChatConversation(OwnedObjectMixin, SingleObjectMixin, _ChatView):
    """One of request.user's chats (404 for anyone else's, and for the setup chat, which is
    at /ai/chat/setup/)."""

    model = Conversation

    def get_queryset(self):
        return super().get_queryset().filter(kind=ConversationKind.CHAT)

    def get_conversation(self):
        return self.get_object()


class SetupPage(_ChatView):
    """The guided "Set up with AI" chat (`ai.setup`): request.user's one setup chat, topic by
    topic. GET shows it (or what it covers and a Start button before it's begun); POST asks
    in it, as the chat page does."""

    def get_conversation(self):
        return setup.conversation_for(self.request.user)

    def get(self, request, *args, **kwargs):
        conversation = self.get_conversation()
        context = _chat_context(request, conversation) | _setup_context(request, conversation)
        return render(request, "ai/setup.html", context)

    def post(self, request, *args, **kwargs):
        if self.get_conversation() is None:
            return redirect("ai_setup")
        return super().post(request, *args, **kwargs)


class SetupStart(View):
    """POST: starts request.user's setup chat with its first topic's opening message (no AI
    call), or goes back to the one they have. Needs AI on."""

    def post(self, request):
        if not services.settings_for(request.user).enabled:
            messages.error(request, "Turn AI on in AI settings to set up with AI.")
        else:
            setup.start(request.user)
        return redirect("ai_setup")


class SetupMove(View):
    """POST: Next, Skip, or reopen a topic (`action` next, skip or open; `topic` for open) in
    request.user's setup chat. Decided in Python, no AI call."""

    def post(self, request):
        conversation = setup.conversation_for(request.user)
        if conversation is None:
            return redirect("ai_setup")
        try:
            setup.move(
                request.user,
                conversation,
                request.POST.get("action", ""),
                request.POST.get("topic", ""),
            )
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        return redirect("ai_setup")


class ChatTurn(OwnedObjectMixin, SingleObjectMixin, View):
    """One of request.user's chat turns waiting on a rate limit (404 for anyone else's). GET
    shows its chat; POST resumes it (the page does at the reset, or "Try now"), or with
    `action=cancel` drops it and puts the question back in the box."""

    model = PendingTurn
    dock = False

    def keep(self, conversation):
        """Called with the chat a resume ended in."""

    def get(self, request, *args, **kwargs):
        pending = self.get_object()
        return _full_page(request, _chat_context(request, pending.conversation))

    def post(self, request, *args, **kwargs):
        pending = self.get_object()
        before = pending.conversation
        if request.POST.get("action") == "cancel":
            question = chat.cancel(request.user, pending)
            context = _chat_context(request, before, question, dock=self.dock)
            return _chat_response(request, before, context)
        on_wait = chat.wait_notifier(request.user, str(pending.pk))
        try:
            found = chat.resume(request.user, pending, TimeBudget(chat.TURN_SECONDS), on_wait)
        except chat.ChatError as error:
            message, fix = _explained(request.user, error)
            context = _chat_context(request, before, error.question, message, dock=self.dock)
            context["fix"] = fix
            return _chat_response(request, before, context)
        self.keep(found.conversation)
        return _after_turn(request, before, found, self.dock)


# --- The assistant panel (the same chat, docked on every other page) ---

# The session's key for the chat the panel last used.
PANEL_CHAT = "ai_panel_chat"


def _panel_chat(request):
    """The chat the panel last used this session, looked up among request.user's own on every
    request (anything else, or a deleted chat, is forgotten), or None for a new chat."""
    try:
        pk = uuid.UUID(str(request.session.get(PANEL_CHAT, "")))
    except ValueError:
        pk = None
    found = _chats(request.user).filter(pk=pk).first() if pk else None
    if found is None:
        request.session.pop(PANEL_CHAT, None)
    return found


def _keep_panel_chat(request, conversation):
    if conversation is not None:
        request.session[PANEL_CHAT] = str(conversation.pk)


class ChatDock(_ChatView):
    """The assistant panel's chat, loaded by htmx into the panel base.html draws on every
    page (`static/js/dock.js`). It is the chat page's chat: the same `chat.ask`, tools,
    limits, waits and proposal cards. GET shows the chat the panel last used (kept in the
    session) or the starter questions for the page it's on (`?from=<key>`, a key only); POST
    asks in that chat, or starts one and keeps it. Without htmx there is no panel: GET goes
    to the full page."""

    dock = True

    def get_conversation(self):
        return _panel_chat(self.request)

    def keep(self, conversation):
        _keep_panel_chat(self.request, conversation)

    def dispatch(self, request, *args, **kwargs):
        # Without htmx a POST behaves as the chat page's does.
        self.dock = bool(request.htmx)
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        conversation = self.get_conversation()
        if not request.htmx:
            page = _opened_from(request)
            if conversation:
                return redirect(conversation)
            return redirect(reverse("ai_chat") + (f"?from={page}" if page else ""))
        context = _chat_context(request, conversation, dock=True)
        return render(request, "ai/partials/chat_panel.html", context)


class ChatDockNew(View):
    """POST: the panel forgets its chat (the chat itself is kept, on the Assistant page) and
    shows the starters again."""

    def post(self, request):
        request.session.pop(PANEL_CHAT, None)
        if not request.htmx:
            return redirect("ai_chat")
        context = _chat_context(request, None, dock=True)
        return render(request, "ai/partials/chat_panel.html", context)


class ChatDockTurn(ChatTurn):
    """A waiting turn resumed or cancelled from the panel (404 for anyone else's)."""

    def dispatch(self, request, *args, **kwargs):
        self.dock = bool(request.htmx)
        return super().dispatch(request, *args, **kwargs)

    def keep(self, conversation):
        _keep_panel_chat(self.request, conversation)


def chat_wait(request, turn):
    """JSON for the chat page while one of its requests is open: whether it's waiting on the
    provider's rate limit, why, and for about how long (request.user's own waits only)."""
    found = chat.current_wait(request.user, str(turn))
    data = {"waiting": False}
    if found:
        words = chat.wait_words(found["seconds"])
        data = {"waiting": True, "seconds": found["seconds"], "reason": found["reason"]}
        data["words"] = words
    response = JsonResponse(data)
    response["Cache-Control"] = "no-store"
    return response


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
# Said when a change a later one replaced is put back (`proposals.restore`).
# Whether the later change still waits too (`proposals.restore`).
KEPT = {
    True: "Both changes are waiting for you.",
    False: "This change is waiting for you again.",
}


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
        context["ai_enabled"] = services.settings_for(user).enabled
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
        except proposals.AlreadyDone as done:
            messages.info(request, done.message)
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
            elif decision == "restore":
                messages.success(request, KEPT[proposals.restore(request.user, proposal)])
            else:
                messages.error(request, "Choose Confirm or Reject.")
        except proposals.AlreadyDone as done:
            messages.info(request, done.message)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        return _after_decision(request, proposal)


# --- Proposals decided in the assistant panel ---

DELETE_IN_PANEL = "Open the delete's own page to confirm it: deletes are confirmed one by one."


def _panel_decided(request, notice="", error=""):
    """The panel after a decision made in it: its chat (kept in the session, checked as
    request.user's own) with what happened, and the Assistant item's count swapped in place."""
    context = _chat_context(request, _panel_chat(request), error=error, dock=True)
    context["notice"] = notice
    context["new_count"] = True
    return render(request, "ai/partials/chat_panel.html", context)


def _panel_applied(request):
    """After a confirm that changed data: htmx reloads the page behind (`HX-Refresh`) so the
    new row shows; dock.js reopens the panel from its remembered open state. The "Done"
    message is left for that reload to show."""
    response = _panel_decided(request)
    response["HX-Refresh"] = "true"
    return response


class ChatDockProposal(ProposalDetail):
    """POST from a card in the assistant panel (htmx): confirms or rejects one of
    request.user's proposals (404 for anyone else's) through the same `proposals` services as
    the proposal page, and answers with the panel. A delete is never confirmed here: its card
    in the panel links to its own page. Without htmx, and on GET, it is the proposal page."""

    def post(self, request, *args, **kwargs):
        if not request.htmx:
            return super().post(request, *args, **kwargs)
        proposal = self.get_object()
        decision = request.POST.get("decision")
        try:
            if decision == "confirm":
                if proposal.is_delete:
                    return _panel_decided(request, error=DELETE_IN_PANEL)
                proposals.confirm(request.user, proposal)
                messages.success(request, f"Done: {proposal.shown_summary}.")
                return _panel_applied(request)
            if decision == "reject":
                proposals.reject(request.user, proposal)
                return _panel_decided(request, notice="Left out. Nothing changed.")
            if decision == "restore":
                return _panel_decided(
                    request, notice=KEPT[proposals.restore(request.user, proposal)]
                )
            return _panel_decided(request, error="Choose Confirm or Reject.")
        except proposals.AlreadyDone as done:
            return _panel_decided(request, notice=done.message)
        except ValidationError as error:
            return _panel_decided(request, error=" ".join(error.messages))


class ChatDockBundle(ProposalBundleDetail):
    """POST from a bundle in the assistant panel (htmx): Confirm all (never the deletes:
    `confirm_bundle` leaves them out) or Reject all, for one of request.user's bundles (404
    for anyone else's), answering with the panel. Without htmx, and on GET, it is the bundle's
    page."""

    def post(self, request, *args, **kwargs):
        if not request.htmx:
            return super().post(request, *args, **kwargs)
        bundle = self.get_object()
        decision = request.POST.get("decision")
        try:
            if decision == "confirm":
                done = proposals.confirm_bundle(request.user, bundle)
                messages.success(
                    request,
                    "Done: " + "; ".join(p.shown_summary for p in bundle.shown if p in done) + ".",
                )
                return _panel_applied(request)
            if decision == "reject":
                proposals.reject_bundle(request.user, bundle)
                return _panel_decided(request, notice="Rejected. Nothing changed.")
            return _panel_decided(request, error="Choose Confirm or Reject.")
        except proposals.AlreadyDone as done:
            return _panel_decided(request, notice=done.message)
        except ValidationError as error:
            return _panel_decided(request, error=" ".join(error.messages))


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
