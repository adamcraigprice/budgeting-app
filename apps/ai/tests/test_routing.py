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
