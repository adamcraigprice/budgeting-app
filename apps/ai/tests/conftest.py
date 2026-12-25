from dataclasses import dataclass, field

import pytest
from django.utils import timezone

from apps.ai import keycheck, routing
from apps.ai.models import AISettings, LLMCredential

GROQ_KEY = "gsk_" + "g" * 48 + "1234"
NEW_GROQ_KEY = "gsk_" + "n" * 48 + "5678"
CF_TOKEN = "cf" + "t" * 36 + "abcd"
CF_ACCOUNT = "0123456789abcdef0123456789ab9f9f"
ANTHROPIC_KEY = "sk-ant-api03-" + "k" * 80 + "wxyz"


@dataclass
class FakeKeyCheck:
    """Stands in for keycheck.validate and list_models: `outcome` per provider is None (accepted),
    keycheck.Rejected or keycheck.Unreachable. Records (provider, api_key, account_id)."""

    outcome: dict = field(default_factory=dict)
    calls: list = field(default_factory=list)
    # The model IDs a provider's list has for the key (default: every model the app offers), or
    # an exception.
    live: dict = field(default_factory=dict)

    def validate(self, provider, api_key, account_id=""):
        self.calls.append((provider, api_key, account_id))
        error = self.outcome.get(provider)
        if error is not None:
            raise error

    def list_models(self, provider, api_key, account_id=""):
        found = self.live.get(provider, routing.all_model_ids(provider))
        if isinstance(found, Exception):
            raise found
        return found


@pytest.fixture
def fake_keycheck(monkeypatch):
    fake = FakeKeyCheck()
    monkeypatch.setattr(keycheck, "validate", fake.validate)
    monkeypatch.setattr(keycheck, "list_models", fake.list_models)
    return fake


def make_key(user, provider="groq", api_key=GROQ_KEY, account_id="", **fields):
    return LLMCredential.objects.create(
        user=user,
        provider=provider,
        api_key=api_key,
        account_id=account_id,
        validated_at=timezone.now(),
        **fields,
    )


def make_settings(user, **fields):
    return AISettings.objects.create(user=user, **fields)


@dataclass
class FakeLLM:
    """Stands in for every provider adapter (`providers.adapter_for`). `replies` is a list of
    ProviderReply objects or provider exceptions, answered in order (the last one repeats).
    Records (provider, api_key, account_id, request) per call."""

    replies: list = field(default_factory=list)
    calls: list = field(default_factory=list)
    # Seconds the gateway waited between 429 retries.
    sleeps: list = field(default_factory=list)

    def complete(self, provider, api_key, account_id, request):
        self.calls.append((provider, api_key, account_id, request))
        answer = self.replies[min(len(self.calls), len(self.replies)) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer


def reply(text="", tool_calls=(), tokens_in=10, tokens_out=5, finish_reason=""):
    from apps.ai.providers import ProviderReply

    return ProviderReply(
        text=text,
        tool_calls=list(tool_calls),
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        finish_reason=finish_reason,
    )


@pytest.fixture
def fake_llm(monkeypatch):
    from apps.ai import gateway, providers

    fake = FakeLLM(replies=[reply("ok")])
    monkeypatch.setattr(providers, "adapter_for", lambda provider: fake.complete)
    monkeypatch.setattr(gateway, "_sleep", fake.sleeps.append)
    return fake


@pytest.fixture
def ai_user(alice):
    """Alice with AI on and a working Groq key."""
    make_key(alice)
    make_settings(alice, enabled=True)
    return alice
