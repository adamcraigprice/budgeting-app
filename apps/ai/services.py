"""Writes to a user's AI settings and LLM keys. Every function takes an Actor and audits through
core. Keys are checked with their provider before they're stored, and a key the provider
refuses is never saved."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core import services
from apps.core.audit import Actor

from . import keycheck, routing
from .models import AISettings, CredentialStatus, LLMCredential, Provider

UNREACHABLE = "Couldn't reach {provider} to check this key. Nothing was saved; try again shortly."
REJECTED = "{provider} rejected this key. Nothing was saved; copy it again from {where}."
REJECTED_CLOUDFLARE = (
    "Cloudflare rejected this token or account ID. Nothing was saved; check both in your "
    "Cloudflare dashboard (Workers AI, Use REST API)."
)
REJECTED_OPENCODE_GO = (
    "OpenCode rejected this key, or the key's workspace has no Go subscription. Nothing was "
    "saved; check both in the OpenCode Console (API Keys, and Go under Billing)."
)
WHERE = {
    Provider.GROQ: "the API Keys page of the Groq console",
    Provider.ANTHROPIC: "the API keys page of the Anthropic Console",
}
NEEDS_KEY = "Add a {provider} key first: AI runs only with your own key."
KEY_NOT_CONNECTED = "Your {provider} key isn't working. Replace it before turning AI on."


def settings_for(user):
    """The user's AISettings, or unsaved defaults (AI off, Groq) when they never saved any."""
    return AISettings.objects.filter(user=user).first() or AISettings(user=user)


def connected_providers(user):
    """The providers this user holds a working key for, in Provider order."""
    saved = set(
        LLMCredential.objects.for_user(user)
        .filter(status=CredentialStatus.CONNECTED)
        .values_list("provider", flat=True)
    )
    return [provider for provider in Provider.values if provider in saved]


def _check(provider, api_key, account_id):
    label = Provider(provider).label
    try:
        keycheck.validate(provider, api_key, account_id)
    except keycheck.Unreachable:
        raise ValidationError(UNREACHABLE.format(provider=label)) from None
    except keycheck.Rejected:
        if provider == Provider.CLOUDFLARE:
            raise ValidationError(REJECTED_CLOUDFLARE) from None
        if provider == Provider.OPENCODE_GO:
            raise ValidationError(REJECTED_OPENCODE_GO) from None
        raise ValidationError(REJECTED.format(provider=label, where=WHERE[provider])) from None


def connect_key(actor, provider, api_key, account_id="", *, user=None):
    """Stores a new key for a provider after the provider accepts it."""
    owner = user or actor.user
    services.check_can_write(actor, owner)
    if LLMCredential.objects.filter(user=owner, provider=provider).exists():
        raise ValidationError("A key for this provider is already saved. Replace it instead.")
    _check(provider, api_key, account_id)
    return services.create(
        actor,
        LLMCredential,
        user=owner,
        provider=provider,
        api_key=api_key,
        account_id=account_id,
        status=CredentialStatus.CONNECTED,
        validated_at=timezone.now(),
    )


def replace_key(actor, credential, api_key, account_id=""):
    """Rotates a key: the new one is checked first, and the old one stays if it fails."""
    stored = LLMCredential.objects.get(pk=credential.pk)
    services.check_can_write(actor, stored.user)
    _check(stored.provider, api_key, account_id)
    return services.update(
        actor,
        credential,
        api_key=api_key,
        account_id=account_id,
        status=CredentialStatus.CONNECTED,
        validated_at=timezone.now(),
    )


def delete_key(actor, credential):
    """Deletes a key. Per-task picks of that provider's models go back to the default, and when
    it was the key of the default provider, AI turns off until the user picks again: the app
    never moves your data to another provider on its own. Returns the settings."""
    services.check_can_write(actor, credential.user)
    with transaction.atomic():
        services.delete(actor, credential)
        current = AISettings.objects.filter(user=credential.user).first()
        if current is None:
            return settings_for(credential.user)
        task_models = {
            task: value
            for task, value in current.task_models.items()
            if (routing.parse_choice(value) or ("",))[0] != credential.provider
        }
        enabled = current.enabled and current.provider != credential.provider
        return services.update(actor, current, task_models=task_models, enabled=enabled)


def _save_settings(actor, user, **fields):
    current = AISettings.objects.filter(user=user).first()
    if current is None:
        return services.create(actor, AISettings, user=user, **fields)
    return services.update(actor, current, **fields)


def set_enabled(actor, enabled, *, user=None):
    """Turns AI on or off. On needs a working key for the default provider."""
    owner = user or actor.user
    services.check_can_write(actor, owner)
    if enabled:
        provider = settings_for(owner).provider
        label = Provider(provider).label
        credential = LLMCredential.objects.filter(user=owner, provider=provider).first()
        if credential is None:
            raise ValidationError(NEEDS_KEY.format(provider=label))
        if credential.status != CredentialStatus.CONNECTED:
            raise ValidationError(KEY_NOT_CONNECTED.format(provider=label))
    return _save_settings(actor, owner, enabled=enabled)


def set_models(actor, provider, task_models, *, user=None):
    """Saves the default provider and the per-task model picks. Every provider named must be
    one the user holds a working key for; a pick equal to the default isn't stored."""
    owner = user or actor.user
    services.check_can_write(actor, owner)
    connected = connected_providers(owner)
    if provider not in connected:
        raise ValidationError(NEEDS_KEY.format(provider=Provider(provider).label))
    picks = {}
    for task_key, value in task_models.items():
        if not value:
            continue
        parsed = routing.parse_choice(value)
        if task_key not in routing.TASKS_BY_KEY or parsed is None:
            raise ValidationError(f"Unknown task or model: {task_key}.")
        if parsed[0] not in connected:
            raise ValidationError(NEEDS_KEY.format(provider=Provider(parsed[0]).label))
        if parsed != (provider, routing.default_model(provider, task_key)):
            picks[task_key] = value
    return _save_settings(actor, owner, provider=provider, task_models=picks)


def mark_invalid(credential):
    """The provider refused a saved key during a call (the gateway): the key stays, shown as
    invalid until the user replaces it, and nothing more is sent with it."""
    if credential.status == CredentialStatus.INVALID:
        return credential
    return services.update(Actor.system(), credential, status=CredentialStatus.INVALID)


def set_token_cap(actor, cap, *, user=None):
    """Saves the user's monthly token limit for AI calls."""
    owner = user or actor.user
    services.check_can_write(actor, owner)
    return _save_settings(actor, owner, monthly_token_cap=cap)
