import json

import pytest
from django.core.exceptions import ValidationError

from apps.ai import routing
from apps.ai.models import AISettings, Provider


def test_every_provider_has_a_default_model_of_each_size_it_offers():
    for provider in Provider.values:
        offered = {model.id: model.size for model in routing.MODELS[provider]}
        for size in (routing.LARGE, routing.SMALL):
            assert offered[routing.DEFAULTS[provider][size]] == size


def test_choices_round_trip_and_unknown_models_dont_parse():
    value = routing.choice_value("cloudflare", "@cf/openai/gpt-oss-120b")
    assert routing.parse_choice(value) == ("cloudflare", "@cf/openai/gpt-oss-120b")
    assert routing.parse_choice("groq:claude-opus-5-5") is None
    assert routing.parse_choice("nope") is None


def test_resolve_falls_back_to_the_default_provider():
    assert routing.resolve("anthropic", {}, "categorize") == ("anthropic", "claude-haiku-5-5")
    assert routing.resolve("groq", {"chat": "bad:value"}, "chat") == ("groq", "openai/gpt-oss-120b")


@pytest.mark.django_db
def test_settings_reject_unknown_tasks_or_models(alice):
    with pytest.raises(ValidationError):
        AISettings(user=alice, task_models={"chat": "groq:nope"}).full_clean()
    with pytest.raises(ValidationError):
        AISettings(user=alice, task_models={"x": "groq:openai/gpt-oss-20b"}).full_clean()
    AISettings(user=alice, task_models={"chat": "groq:openai/gpt-oss-20b"}).full_clean()


def test_groq_models_are_in_its_live_list():
    """Groq's live model list, saved from the dev key (fixtures/groq_models.json). Refresh it
    with `manage.py check_ai_models` when Groq's list changes."""
    from pathlib import Path

    snapshot = Path(__file__).parent / "fixtures" / "groq_models.json"
    live = set(json.loads(snapshot.read_text())["ids"])
    assert routing.all_model_ids("groq") <= live


def test_small_defaults():
    assert routing.DEFAULTS["groq"]["small"] == "openai/gpt-oss-20b"
    assert routing.DEFAULTS["cloudflare"]["small"] == "@cf/meta/llama-3.1-8b-instruct-fast"
    assert routing.DEFAULTS["anthropic"]["small"] == "claude-haiku-5-5"


def test_every_task_caps_its_output():
    for task in routing.TASKS:
        assert 0 < task.max_tokens <= 8000
        assert routing.max_tokens(task.key) == task.max_tokens
        assert routing.max_tokens(task.key, 10**6) == task.max_tokens
        assert routing.max_tokens(task.key, 50) == 50


def test_a_task_can_cap_one_provider_lower():
    assert routing.max_tokens("chat", provider="groq") == routing.GROQ_CHAT_MAX_TOKENS == 2000
    assert routing.max_tokens("chat", 10**6, "groq") == 2000
    assert routing.max_tokens("chat", 500, "groq") == 500
    for provider in ("cloudflare", "anthropic", None):
        assert routing.max_tokens("chat", provider=provider) == 4000
    assert routing.max_tokens("proposals", provider="groq") == 4000
