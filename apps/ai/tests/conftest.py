from dataclasses import dataclass, field

import pytest
from django.utils import timezone

from apps.ai import keycheck
from apps.ai.models import AISettings, LLMCredential

GROQ_KEY = "gsk_" + "g" * 48 + "1234"
NEW_GROQ_KEY = "gsk_" + "n" * 48 + "5678"
CF_TOKEN = "cf" + "t" * 36 + "abcd"
CF_ACCOUNT = "0123456789abcdef0123456789ab9f9f"
ANTHROPIC_KEY = "sk-ant-api03-" + "k" * 80 + "wxyz"


@dataclass
class FakeKeyCheck:
    """Stands in for keycheck.validate: `outcome` per provider is None (accepted),
    keycheck.Rejected or keycheck.Unreachable. Records (provider, api_key, account_id)."""

    outcome: dict = field(default_factory=dict)
    calls: list = field(default_factory=list)

    def validate(self, provider, api_key, account_id=""):
        self.calls.append((provider, api_key, account_id))
        error = self.outcome.get(provider)
        if error is not None:
            raise error


@pytest.fixture
def fake_keycheck(monkeypatch):
    fake = FakeKeyCheck()
    monkeypatch.setattr(keycheck, "validate", fake.validate)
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
