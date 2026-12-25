import html
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.urls import reverse

from apps.ai import gateway, keycheck, routing
from apps.ai.models import (
    AISettings,
    AIUsage,
    CallStatus,
    ChatMessage,
    Conversation,
    LLMCallLog,
)

from .conftest import GROQ_KEY, make_key, make_settings

pytestmark = pytest.mark.django_db


def log(user, **fields):
    defaults = {"provider": "groq", "model": "openai/gpt-oss-20b", "task": "categorize"}
    return LLMCallLog.objects.create(user=user, **{**defaults, **fields})


def text(response):
    return html.unescape(response.content.decode())


def test_activity_lists_the_users_own_calls(client, alice, bob):
    log(alice, status=CallStatus.OK, tokens_in=1200, tokens_out=34, payload="Pizza Nova")
    log(alice, status=CallStatus.BLOCKED, task="chat", blocked_kinds="card_number,email")
    log(bob, status=CallStatus.OK, task="summaries")
    AIUsage.objects.create(user=alice, month=gateway._month_start(), tokens_in=1200, tokens_out=34)
    client.force_login(alice)
    page = text(client.get(reverse("ai_activity")))
    assert "Category suggestions" in page and "GPT-OSS 20B" in page
    assert "1,234" in page and "of 1,000,000 tokens" in page
    assert "Looked like: card number, email address" in page
    assert "Check-ins and monthly summaries" not in page
    assert "Pizza Nova" not in page


def asked(user, question, tools):
    chat = Conversation.objects.create(user=user, title="A chat")
    ChatMessage.objects.create(user=user, conversation=chat, role="user", content=question)
    ChatMessage.objects.create(
        user=user, conversation=chat, role="assistant", content="ok", tools_used=tools
    )


def test_activity_says_what_each_question_looked_at(client, alice, bob):
    """A row a call showed nothing of what was sent, though the page promised it (ISSUE-414)."""
    asked(alice, "How much on dining?", ["Spending, December 2026", {"label": "Your budgets"}])
    asked(alice, "Set it to 200", ["Proposed a change"])
    asked(bob, "Bob's own question", ["Goals"])
    client.force_login(alice)
    page = text(client.get(reverse("ai_activity")))
    assert "How much on dining?</a>" in page
    assert "Looked at: Spending, December 2026; Your budgets." in page
    assert "Looked at: nothing else." in page
    assert "Bob's own question" not in page
    only_suggestions = text(client.get(reverse("ai_activity") + "?task=suggestions"))
    assert "How much on dining?" not in only_suggestions


def test_activity_empty(client, alice):
    client.force_login(alice)
    page = text(client.get(reverse("ai_activity")))
    assert "No AI requests yet." in page
    # an Assistant tab: its own name, no crumb to AI settings, no link to the chat tab
    assert "<h1>Activity</h1>" in page and "← AI settings" not in page
    assert "Open the chat" not in page


def test_activity_says_when_ai_is_off(client, alice):
    client.force_login(alice)
    page = text(client.get(reverse("ai_activity")))
    assert "AI is off, so nothing is being sent." in page
    assert f'href="{reverse("ai_settings")}">Open AI settings</a>' in page
    assert "Save limit" in page  # the limit and the record stay
    AISettings.objects.update_or_create(user=alice, defaults={"enabled": True})
    assert "AI is off" not in text(client.get(reverse("ai_activity")))


def test_settings_page_links_to_activity(client, alice):
    client.force_login(alice)
    assert reverse("ai_activity") in text(client.get(reverse("ai_settings")))


def test_saving_the_limit(client, alice):
    client.force_login(alice)
    response = client.post(reverse("ai_token_cap"), {"monthly_token_cap": "250000"})
    assert response.status_code == 302
    assert AISettings.objects.get(user=alice).monthly_token_cap == 250000


@pytest.mark.parametrize("value", ["5", str(routing.MAX_MONTHLY_TOKEN_CAP + 1), "lots"])
def test_out_of_range_limits_are_refused(client, alice, value):
    client.force_login(alice)
    response = client.post(reverse("ai_token_cap"), {"monthly_token_cap": value})
    assert response.status_code == 200
    assert not AISettings.objects.filter(user=alice).exists()


def test_limit_keeps_other_settings(client, alice):
    make_settings(alice, enabled=True, task_models={"chat": "groq:qwen/qwen3.8-27b"})
    client.force_login(alice)
    client.post(reverse("ai_token_cap"), {"monthly_token_cap": "50000"})
    current = AISettings.objects.get(user=alice)
    assert (current.enabled, current.task_models["chat"]) == (True, "groq:qwen/qwen3.8-27b")


def check_models(*args):
    out = StringIO()
    call_command("check_ai_models", *args, stdout=out)
    return out.getvalue()


def test_check_ai_models_compares_with_the_live_list(alice, settings, monkeypatch):
    settings.DEBUG = True
    make_key(alice)
    calls = []

    def live(provider, api_key, account_id=""):
        calls.append((provider, api_key))
        return routing.all_model_ids(provider) | {"other"}

    monkeypatch.setattr(keycheck, "list_models", live)
    output = check_models("--email", alice.email)
    assert "Groq: all 3 models offered." in output
    assert "Anthropic: skipped" in output
    assert calls == [("groq", GROQ_KEY)]


def test_check_ai_models_reports_missing_ids(alice, settings, monkeypatch):
    settings.DEBUG = True
    make_key(alice)
    monkeypatch.setattr(keycheck, "list_models", lambda *a: {"openai/gpt-oss-120b"})
    with pytest.raises(CommandError):
        check_models("--email", alice.email)


def test_check_ai_models_needs_debug(alice, settings):
    settings.DEBUG = False
    with pytest.raises(CommandError, match="DEBUG"):
        check_models("--email", alice.email)
