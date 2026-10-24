from django.core.exceptions import ValidationError
from django.db import models

from apps.core.fields import EncryptedTextField
from apps.core.models import OwnedModel

from . import routing


class Provider(models.TextChoices):
    GROQ = routing.GROQ, "Groq"
    CLOUDFLARE = routing.CLOUDFLARE, "Cloudflare Workers AI"
    ANTHROPIC = routing.ANTHROPIC, "Anthropic"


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
    # The provider whose default models run every task the user hasn't picked a model for.
    provider = models.CharField(max_length=12, choices=Provider.choices, default=Provider.GROQ)
    # {task key: "provider:model id"} (routing.choice_value); a missing task uses the default.
    task_models = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = "AI settings"
        verbose_name_plural = "AI settings"
        constraints = [models.UniqueConstraint(fields=["user"], name="one_ai_settings_per_user")]

    def __str__(self):
        return "AI settings"

    def model_for(self, task_key):
        """(provider, model id) for a task (routing.resolve)."""
        return routing.resolve(self.provider, self.task_models, task_key)

    def clean(self):
        if not isinstance(self.task_models, dict):
            raise ValidationError({"task_models": "Expected a mapping of tasks to models."})
        for task_key, value in self.task_models.items():
            if task_key not in routing.TASKS_BY_KEY or routing.parse_choice(str(value)) is None:
                raise ValidationError({"task_models": f"Unknown task or model: {task_key}."})
