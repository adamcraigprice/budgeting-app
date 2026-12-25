import json

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.fields import EncryptedTextField
from apps.core.models import OwnedModel

from . import routing


class Provider(models.TextChoices):
    GROQ = routing.GROQ, "Groq"
    CLOUDFLARE = routing.CLOUDFLARE, "Cloudflare Workers AI"
    ANTHROPIC = routing.ANTHROPIC, "Anthropic"
    OPENCODE_GO = routing.OPENCODE_GO, "OpenCode Go"


class CredentialStatus(models.TextChoices):
    CONNECTED = "connected"
    # Set when a provider later refuses a saved key (the gateway); rejected keys are never saved.
    INVALID = "invalid"


def hint(value):
    """The last 4 characters, the only part of a key the app ever shows."""
    return f"…{value[-4:]}" if value else ""


class LLMCredential(OwnedModel):
    """A user's own API key for one LLM provider (Cloudflare also needs the account ID). Every
    LLM call for this user is made with it; there is no global key. Checked with the provider
    before it's saved (`validated_at`)."""

    provider = models.CharField(max_length=12, choices=Provider.choices)
    api_key = EncryptedTextField()
    account_id = EncryptedTextField(blank=True)
    status = models.CharField(
        max_length=10, choices=CredentialStatus.choices, default=CredentialStatus.CONNECTED
    )
    validated_at = models.DateTimeField()
    # Which of the app's models (routing.MODELS) the key's own model list had when it was
    # checked, best first. None: not known (the list couldn't be read, or the key was saved
    # before this was kept).
    offered_models = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ["provider"]
        verbose_name = "LLM credential"
        constraints = [
            models.UniqueConstraint(fields=["user", "provider"], name="one_llm_key_per_provider")
        ]

    def __str__(self):
        return f"{self.get_provider_display()} key"

    @property
    def api_key_hint(self):
        return hint(self.api_key)

    @property
    def account_id_hint(self):
        return hint(self.account_id)

    def clean(self):
        if self.provider == Provider.CLOUDFLARE and not self.account_id:
            raise ValidationError({"account_id": "Cloudflare needs your account ID."})
        if self.provider != Provider.CLOUDFLARE and self.account_id:
            raise ValidationError({"account_id": "Only Cloudflare keys have an account ID."})


class AISettings(OwnedModel):
    """A user's AI choices, made the first time they save any. Without a row, AI is off and the
    defaults apply (`services.settings_for`)."""

    enabled = models.BooleanField(default=False)
    # The provider whose best model runs every task the user hasn't picked a model for.
    provider = models.CharField(max_length=12, choices=Provider.choices, default=Provider.GROQ)
    # {task key: "provider:model id"} (routing.choice_value), picked on the Advanced page; a
    # missing task is automatic.
    task_models = models.JSONField(default=dict, blank=True)
    # Tokens (in + out) the gateway may spend for this user in a calendar month.
    monthly_token_cap = models.PositiveIntegerField(
        default=routing.DEFAULT_MONTHLY_TOKEN_CAP,
        validators=[
            MinValueValidator(routing.MIN_MONTHLY_TOKEN_CAP),
            MaxValueValidator(routing.MAX_MONTHLY_TOKEN_CAP),
        ],
    )

    class Meta:
        verbose_name = "AI settings"
        verbose_name_plural = "AI settings"
        constraints = [models.UniqueConstraint(fields=["user"], name="one_ai_settings_per_user")]

    def __str__(self):
        return "AI settings"

    def clean(self):
        if not isinstance(self.task_models, dict):
            raise ValidationError({"task_models": "Expected a mapping of tasks to models."})
        for task_key, value in self.task_models.items():
            if task_key not in routing.TASKS_BY_KEY or routing.parse_choice(str(value)) is None:
                raise ValidationError({"task_models": f"Unknown task or model: {task_key}."})


class CallStatus(models.TextChoices):
    OK = "ok", "Answered"
    BLOCKED = "blocked", "Blocked"
    OVER_CAP = "over_cap", "Monthly limit reached"
    RATE_LIMITED = "rate_limited", "Provider busy"
    ERROR = "error", "Failed"


class LLMCallLog(OwnedModel):
    """One gateway call, sent or not. `payload` and `response` hold redacted copies (the
    scanner's `[REDACTED:<kind>]`), encrypted; a blocked call keeps only the pattern types
    (`blocked_kinds`), never the matched text or the payload. Written by the gateway only."""

    provider = models.CharField(max_length=12, choices=Provider.choices)
    model = models.CharField(max_length=100)
    task = models.CharField(max_length=32)
    status = models.CharField(max_length=12, choices=CallStatus.choices)
    # Comma-separated scanner kinds (scanner.LABELS keys), for blocked calls.
    blocked_kinds = models.CharField(max_length=200, blank=True)
    # A short code for a failure ("key_rejected", "http_500", "invalid_tool_call", ...).
    error = models.CharField(max_length=40, blank=True)
    payload = EncryptedTextField(blank=True)
    response = EncryptedTextField(blank=True)
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    latency_ms = models.PositiveIntegerField(default=0)
    # The provider whose daily limit sent this call here instead ("" when it didn't fall back).
    fallback_from = models.CharField(max_length=12, choices=Provider.choices, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "LLM call log"
        indexes = [models.Index(fields=["user", "-created_at"])]

    def __str__(self):
        return f"{self.task} via {self.provider} ({self.status})"

    @property
    def blocked_kind_list(self):
        return [kind for kind in self.blocked_kinds.split(",") if kind]


class AIUsage(OwnedModel):
    """A user's gateway usage in one calendar month (`month` is its first day)."""

    month = models.DateField()
    tokens_in = models.PositiveBigIntegerField(default=0)
    tokens_out = models.PositiveBigIntegerField(default=0)
    requests = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-month"]
        verbose_name = "AI usage"
        verbose_name_plural = "AI usage"
        constraints = [
            models.UniqueConstraint(fields=["user", "month"], name="one_ai_usage_per_month")
        ]

    def __str__(self):
        return f"AI usage {self.month:%Y-%m}"

    @property
    def tokens(self):
        return self.tokens_in + self.tokens_out


class SuggestionStatus(models.TextChoices):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DISMISSED = "dismissed"
    # The AI looked and had nothing to offer; kept so the row isn't asked about again.
    EMPTY = "empty"


class Suggestion(OwnedModel):
    """The AI's suggestion for a saved transaction: a category and/or a tidier merchant name.
    It changes nothing until the user accepts it (`suggestions.accept`). One per transaction:
    a transaction without one is still queued for the AI."""

    transaction = models.OneToOneField(
        "transactions.Transaction", on_delete=models.CASCADE, related_name="ai_suggestion"
    )
    category = models.ForeignKey(
        "transactions.Category", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    merchant_name = models.CharField(max_length=100, blank=True)
    status = models.CharField(
        max_length=10, choices=SuggestionStatus.choices, default=SuggestionStatus.PENDING
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "AI suggestion"

    def __str__(self):
        return f"AI suggestion ({self.status})"


class FinancialProfile(OwnedModel):
    """The compact context every chat turn starts from (`prompt_data.financial_profile`),
    cached as JSON text and rebuilt when the day changes or the data behind it does
    (`fingerprint`, see `chat.profile_for`)."""

    content = EncryptedTextField()
    fingerprint = models.CharField(max_length=64)
    built_at = models.DateTimeField()

    class Meta:
        verbose_name = "financial profile"
        constraints = [
            models.UniqueConstraint(fields=["user"], name="one_financial_profile_per_user")
        ]

    def __str__(self):
        return "Financial profile"


class ConversationKind(models.TextChoices):
    CHAT = "chat"
    # The guided "Set up with AI" chat (`ai.setup`): one per user, topic by topic.
    SETUP = "setup"


class Conversation(OwnedModel):
    """One chat: the user's questions and the AI's answers, kept until the user deletes it."""

    # The start of the first question, shown in the list of chats.
    title = EncryptedTextField()
    kind = models.CharField(
        max_length=10, choices=ConversationKind.choices, default=ConversationKind.CHAT
    )
    # A setup chat's place (`ai.setup.State` as JSON): the current topic, when it opened, and
    # the topics done or skipped. Empty for a chat.
    setup_state = EncryptedTextField(blank=True)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [models.Index(fields=["user", "-updated_at"])]

    def __str__(self):
        return "Chat"

    def get_absolute_url(self):
        from django.urls import reverse

        if self.kind == ConversationKind.SETUP:
            return reverse("ai_setup")
        return reverse("ai_chat_conversation", kwargs={"pk": self.pk})


class ChatRole(models.TextChoices):
    USER = "user"
    ASSISTANT = "assistant"


class ChatMessage(OwnedModel):
    """A question, or the AI's answer to it. Only answered turns are saved: a blocked or
    failed question is never stored."""

    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="messages"
    )
    role = models.CharField(max_length=10, choices=ChatRole.choices)
    content = EncryptedTextField()
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    # Labels of the read-only tools the answer used ("Spending, Oct 2026"); a scenario's is
    # {"label", "url"}: the Scenarios page with its inputs, built by the app (no free text), and
    # app help's is {"label", "links": [{"label", "url"}]}, with "instant" when the app answered
    # it without the AI.
    tools_used = models.JSONField(default=list, blank=True)
    # Keys of the toolsets the answer's turn used (`ai.toolsets`), so later questions in the
    # chat get them too.
    toolsets = models.JSONField(default=list, blank=True)
    # Numbers in the answer the app didn't compute (not in the profile or a tool result).
    unverified_numbers = models.JSONField(default=list, blank=True)
    # The answer touches investing: shown with the education-only note.
    investment_note = models.BooleanField(default=False)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.role} message"

    @property
    def shown(self):
        """The text as the user reads it: the names the AI wasn't told put in."""
        from . import refs

        return refs.with_names(self.user, self.content)

    @property
    def by_app(self):
        """The app answered this itself, with no AI call (`ai.apphelp`)."""
        return any(isinstance(used, dict) and used.get("instant") for used in self.tools_used)


class PendingTurn(OwnedModel):
    """A chat turn waiting for the provider's rate limit to refill, between requests (no
    background workers). It holds the question and everything the turn did so far (the
    messages sent and the tools' answers, its draft proposals, tokens and rounds used), so the
    browser's resume carries on without asking again or redoing a tool call. It's deleted
    when the turn is answered, fails or is cancelled; only then is anything saved as a chat
    message (`chat.ask`, `chat.resume`)."""

    # None while the turn is the first question of a new chat.
    conversation = models.ForeignKey(
        Conversation,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="pending_turns",
    )
    question = EncryptedTextField()
    # The turn so far as JSON (`chat._TurnState`).
    state = EncryptedTextField()
    # When the provider's limit should hold the next call, and why it waits.
    resume_at = models.DateTimeField()
    reason = models.CharField(max_length=300, blank=True)
    # Set while a request is working on the turn, so two tabs can't run it twice.
    lease_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return "Waiting chat turn"


class ProposalStatus(models.TextChoices):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    # Left pending past `proposals.EXPIRY_DAYS`: it can no longer be confirmed.
    EXPIRED = "expired"


class ProposalVerb(models.TextChoices):
    """What a proposal does, from its tool's name (`kinds.base.VERBS`): pages and Confirm all
    treat deletes apart."""

    ADD = "add"
    SET = "set"
    UPDATE = "update"
    END = "end"
    DELETE = "delete"


class ProposalBundle(OwnedModel):
    """The proposals the AI made in one chat answer, decided together: Confirm all applies
    every pending one in one transaction. `effect` is the Python-computed effect on projected
    monthly savings (`planning.plan.compare`), stored when the bundle is saved and again when
    it's confirmed; a page recomputes it from today's data while any proposal is pending."""

    conversation = models.ForeignKey(
        Conversation, on_delete=models.SET_NULL, null=True, blank=True, related_name="bundles"
    )
    message = models.ForeignKey(
        ChatMessage, on_delete=models.SET_NULL, null=True, blank=True, related_name="bundles"
    )
    # JSON: {"rows": [[label, text]], "months": [[month, now, with, change]], "notes": [text]}.
    effect = EncryptedTextField(blank=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = "AI proposal bundle"

    def __str__(self):
        return "AI proposal bundle"

    def get_absolute_url(self):
        from django.urls import reverse

        return reverse("ai_proposal_bundle", kwargs={"pk": self.pk})

    @property
    def effect_data(self):
        return json.loads(self.effect) if self.effect else None


class AIProposal(OwnedModel):
    """A change the AI proposed with one of the propose tools (`kinds.KINDS`): the
    validated values, a summary and a Python-computed preview. Nothing changes until the user
    confirms it; then it's applied through the app's services in one transaction, and each
    write's AuditEvent is by the AI and links back here. The values, summary and preview hold
    labels the user typed, so they're encrypted."""

    conversation = models.ForeignKey(
        Conversation, on_delete=models.SET_NULL, null=True, blank=True, related_name="proposals"
    )
    # The AI answer it came with.
    message = models.ForeignKey(
        ChatMessage, on_delete=models.SET_NULL, null=True, blank=True, related_name="proposals"
    )
    # The answer's proposals, decided together.
    bundle = models.ForeignKey(ProposalBundle, on_delete=models.CASCADE, related_name="proposals")
    tool = models.CharField(max_length=40)
    verb = models.CharField(max_length=6, choices=ProposalVerb.choices, default=ProposalVerb.ADD)
    summary = EncryptedTextField()
    # JSON: the model fields it sets ({"amount": "795.00", "category": "<uuid>", ...}).
    args = EncryptedTextField()
    # JSON: {"rows": [[label, text]], "months": [[month, payments, total]], "notes": [text]}, and
    # what a kind adds ("warnings": shown while it waits, "private_rows": never for the AI).
    preview = EncryptedTextField()
    status = models.CharField(
        max_length=10, choices=ProposalStatus.choices, default=ProposalStatus.PENDING
    )
    # The user changed the AI's values before deciding.
    tweaked = models.BooleanField(default=False)
    decided_at = models.DateTimeField(null=True, blank=True)
    # What confirming wrote: [{"type": "planning.incomeperiod", "id": "<uuid>", "action"}].
    applied = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = "AI proposal"
        indexes = [models.Index(fields=["user", "status"])]

    def __str__(self):
        return f"AI proposal ({self.status})"

    def get_absolute_url(self):
        from django.urls import reverse

        return reverse("ai_proposal", kwargs={"pk": self.pk})

    @property
    def args_data(self):
        return json.loads(self.args)

    @property
    def preview_data(self):
        return json.loads(self.preview)

    @property
    def is_delete(self):
        """A delete: shown in red, confirmed on its own, never part of Confirm all."""
        return self.verb == ProposalVerb.DELETE
