"""seed_dev_credentials stores the dev-only LLM keys as the dev user's own keys, through the
same checked services as the AI settings page (the Plaid part: plaid_sync/tests)."""

from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from apps.ai import keycheck
from apps.ai.models import CredentialStatus, LLMCredential

from .conftest import ANTHROPIC_KEY, CF_ACCOUNT, CF_TOKEN, GROQ_KEY, NEW_GROQ_KEY, make_key

pytestmark = pytest.mark.django_db

ALL = ("GROQ_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "ANTHROPIC_API_KEY")


@pytest.fixture
def dev_env(monkeypatch, settings):
    settings.DEBUG = True
    for name in ("PLAID_CLIENT_ID", "PLAID_SECRET", *ALL):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def seed(*args):
    out = StringIO()
    call_command("seed_dev_credentials", *args, stdout=out)
    return out.getvalue()


def test_refuses_without_debug(alice, dev_env, settings, fake_keycheck):
    settings.DEBUG = False
    dev_env.setenv("GROQ_API_KEY", GROQ_KEY)
    with pytest.raises(CommandError, match="only runs with DEBUG on"):
        seed("--email", alice.email)
    assert fake_keycheck.calls == []


def test_saves_every_provider_that_is_set(alice, dev_env, fake_keycheck):
    dev_env.setenv("GROQ_API_KEY", GROQ_KEY)
    dev_env.setenv("CLOUDFLARE_API_TOKEN", CF_TOKEN)
    dev_env.setenv("CLOUDFLARE_ACCOUNT_ID", CF_ACCOUNT)
    dev_env.setenv("ANTHROPIC_API_KEY", ANTHROPIC_KEY)
    output = seed("--email", alice.email)
    saved = {c.provider: c for c in LLMCredential.objects.filter(user=alice)}
    assert saved["groq"].api_key == GROQ_KEY
    assert (saved["cloudflare"].api_key, saved["cloudflare"].account_id) == (CF_TOKEN, CF_ACCOUNT)
    assert saved["anthropic"].api_key == ANTHROPIC_KEY
    assert {call[0] for call in fake_keycheck.calls} == {"groq", "cloudflare", "anthropic"}
    for secret in (GROQ_KEY, CF_TOKEN, CF_ACCOUNT, ANTHROPIC_KEY):
        assert secret not in output
    assert "…1234" in output


def test_only_groq(alice, dev_env, fake_keycheck):
    dev_env.setenv("GROQ_API_KEY", GROQ_KEY)
    seed("--email", alice.email)
    assert list(LLMCredential.objects.values_list("provider", flat=True)) == ["groq"]


def test_replaces_a_saved_key(alice, dev_env, fake_keycheck):
    make_key(alice, status=CredentialStatus.INVALID)
    dev_env.setenv("GROQ_API_KEY", NEW_GROQ_KEY)
    seed("--email", alice.email)
    credential = LLMCredential.objects.get(user=alice)
    assert (credential.api_key, credential.status) == (NEW_GROQ_KEY, CredentialStatus.CONNECTED)


def test_a_rejected_key_fails_and_saves_nothing(alice, dev_env, fake_keycheck):
    fake_keycheck.outcome["groq"] = keycheck.Rejected()
    dev_env.setenv("GROQ_API_KEY", GROQ_KEY)
    with pytest.raises(CommandError, match="Groq rejected"):
        seed("--email", alice.email)
    assert not LLMCredential.objects.exists()


@pytest.mark.parametrize("only", ["CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"])
def test_half_a_cloudflare_key_fails(alice, dev_env, fake_keycheck, only):
    dev_env.setenv(only, CF_TOKEN if only == "CLOUDFLARE_API_TOKEN" else CF_ACCOUNT)
    with pytest.raises(
        CommandError, match="Set both CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID"
    ):
        seed("--email", alice.email)
    assert fake_keycheck.calls == []


def test_nothing_set_fails(alice, dev_env):
    with pytest.raises(CommandError, match="Nothing to seed"):
        seed("--email", alice.email)
