import json

import pytest
from django.core.exceptions import ValidationError

from apps.ai import routing
from apps.ai.models import AISettings, Provider

BEST = {
    "groq": "openai/gpt-oss-120b",
    "cloudflare": "@cf/openai/gpt-oss-120b",
    "anthropic": "claude-opus-5-5",
    "opencode_go": "glm-5.4",
}


@pytest.mark.parametrize("provider", Provider.values)
def test_every_task_uses_the_keys_best_model(provider):
    for task in routing.TASKS:
        assert routing.pick(provider, {}, task.key, {provider: None}) == (provider, BEST[provider])


def test_the_best_model_is_the_best_one_the_key_offers():
    offered = {"opencode_go": ["minimax-m4", "glm-5.3-flash"]}
    assert routing.pick("opencode_go", {}, "chat", offered) == ("opencode_go", "minimax-m4")
    # A list with none of the app's models says nothing about them: the usual ranking stands.
    assert routing.best_model("opencode_go", []) == "glm-5.4"


def test_a_pick_wins_while_its_key_works_and_offers_it():
    picks = {"chat": "anthropic:claude-sonnet-5-5"}
    both = {"groq": None, "anthropic": None}
    assert routing.pick("groq", picks, "chat", both) == ("anthropic", "claude-sonnet-5-5")
    assert routing.pick("groq", picks, "chat", {"groq": None}) == ("groq", BEST["groq"])
    without = {"groq": None, "anthropic": ["claude-haiku-5-5"]}
    assert routing.pick("groq", picks, "chat", without) == ("groq", BEST["groq"])


def test_only_tasks_a_call_uses_can_be_picked():
    """A choice for a task nothing calls would do nothing."""
    assert [task.key for task in routing.PICKABLE] == [
        "chat",
        "categorize",
        "merchant_names",
        "summaries",
    ]


def test_choices_round_trip_and_unknown_models_dont_parse():
    value = routing.choice_value("cloudflare", "@cf/openai/gpt-oss-120b")
    assert routing.parse_choice(value) == ("cloudflare", "@cf/openai/gpt-oss-120b")
    assert routing.parse_choice("groq:claude-opus-5-5") is None
    assert routing.parse_choice("nope") is None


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


def test_every_task_caps_its_output():
    for task in routing.TASKS:
        assert 0 < task.max_tokens <= 8000
        assert routing.max_tokens(task.key) == task.max_tokens
        assert routing.max_tokens(task.key, 10**6) == task.max_tokens
        assert routing.max_tokens(task.key, 50) == 50


def test_a_task_can_cap_one_provider_lower():
    assert routing.max_tokens("chat", provider="groq") == routing.GROQ_CHAT_MAX_TOKENS == 1200
    assert routing.max_tokens("chat", 10**6, "groq") == 1200
    assert routing.max_tokens("chat", 500, "groq") == 500
    assert routing.max_tokens("chat", provider="cloudflare") == 4000
    for provider in ("anthropic", "opencode_go", None):
        assert routing.max_tokens("chat", provider=provider) == routing.THINKING_MAX_TOKENS
    assert routing.max_tokens("proposals", provider="groq") == 4000


def test_models_that_think_unasked_get_the_tasks_whole_cap():
    """A batch sizes max_tokens to its answer; a model that thinks first would be cut off."""
    for provider in ("anthropic", "opencode_go"):
        assert routing.max_tokens("categorize", 700, provider) == 4000
        assert routing.max_tokens("summaries", 1500, provider) == routing.THINKING_MAX_TOKENS
    for provider in ("groq", "cloudflare"):
        assert routing.max_tokens("categorize", 700, provider) == 700
    assert routing.max_tokens("categorize", provider="groq") == 2000
