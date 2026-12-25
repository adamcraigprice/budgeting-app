import importlib

import pytest
from django.apps import apps as global_apps
from django.core.exceptions import PermissionDenied, ValidationError

from apps.ai import keycheck, services
from apps.ai.models import AISettings, CredentialStatus, LLMCredential
from apps.core.audit import Actor
from apps.core.models import AuditEvent

from .conftest import (
    CF_ACCOUNT,
    CF_TOKEN,
    GROQ_KEY,
    NEW_GROQ_KEY,
    make_key,
    make_settings,
)

pytestmark = pytest.mark.django_db


def actor(user):
    return Actor.for_user(user)


def test_settings_default_to_off_with_groq_and_are_not_saved(alice):
    current = services.settings_for(alice)
    assert (current.enabled, current.provider, current.task_models) == (False, "groq", {})
    assert current.pk is None or not AISettings.objects.exists()


def test_connect_checks_the_key_with_the_provider_then_stores_it_encrypted(alice, fake_keycheck):
    credential = services.connect_key(actor(alice), "groq", GROQ_KEY)
    assert fake_keycheck.calls == [("groq", GROQ_KEY, "")]
    stored = LLMCredential.objects.get(user=alice)
    assert (stored.provider, stored.api_key, stored.status) == ("groq", GROQ_KEY, "connected")
    assert credential.api_key_hint == "…1234"
    event = AuditEvent.objects.get(user=alice, object_type="ai.llmcredential")
    assert event.changes["api_key"] == {"changed": True}
    assert GROQ_KEY not in str(event.changes)


def test_cloudflare_needs_and_stores_the_account_id(alice, fake_keycheck):
    credential = services.connect_key(actor(alice), "cloudflare", CF_TOKEN, CF_ACCOUNT)
    assert fake_keycheck.calls == [("cloudflare", CF_TOKEN, CF_ACCOUNT)]
    assert credential.account_id == CF_ACCOUNT
    assert credential.account_id_hint == "…9f9f"
    with pytest.raises(ValidationError):
        services.connect_key(actor(alice), "anthropic", "sk-ant-" + "x" * 40, CF_ACCOUNT)


@pytest.mark.parametrize(
    ("error", "message"),
    [(keycheck.Rejected(), "Groq rejected this key"), (keycheck.Unreachable(), "Couldn't reach")],
)
def test_a_key_the_provider_doesnt_accept_is_never_saved(alice, fake_keycheck, error, message):
    fake_keycheck.outcome["groq"] = error
    with pytest.raises(ValidationError, match=message):
        services.connect_key(actor(alice), "groq", GROQ_KEY)
    assert not LLMCredential.objects.exists()


def test_cloudflare_rejection_names_the_token_and_account(alice, fake_keycheck):
    fake_keycheck.outcome["cloudflare"] = keycheck.Rejected()
    with pytest.raises(ValidationError, match="token or account ID"):
        services.connect_key(actor(alice), "cloudflare", CF_TOKEN, CF_ACCOUNT)


def test_one_key_per_provider(alice, fake_keycheck):
    make_key(alice)
    with pytest.raises(ValidationError, match="Replace it instead"):
        services.connect_key(actor(alice), "groq", NEW_GROQ_KEY)
    assert fake_keycheck.calls == []


def test_replace_rotates_after_the_check(alice, fake_keycheck):
    credential = make_key(alice, status=CredentialStatus.INVALID)
    services.replace_key(actor(alice), credential, NEW_GROQ_KEY)
    stored = LLMCredential.objects.get(pk=credential.pk)
    assert (stored.api_key, stored.status) == (NEW_GROQ_KEY, "connected")


def test_a_rejected_replacement_keeps_the_old_key(alice, fake_keycheck):
    credential = make_key(alice)
    fake_keycheck.outcome["groq"] = keycheck.Rejected()
    with pytest.raises(ValidationError):
        services.replace_key(actor(alice), credential, NEW_GROQ_KEY)
    assert LLMCredential.objects.get(pk=credential.pk).api_key == GROQ_KEY


def test_nobody_writes_another_users_keys(alice, bob, fake_keycheck):
    credential = make_key(alice)
    with pytest.raises(PermissionDenied):
        services.replace_key(actor(bob), credential, NEW_GROQ_KEY)
    with pytest.raises(PermissionDenied):
        services.delete_key(actor(bob), credential)
    with pytest.raises(PermissionDenied):
        services.connect_key(actor(bob), "groq", GROQ_KEY, user=alice)
    assert fake_keycheck.calls == []
    assert LLMCredential.objects.get(pk=credential.pk).api_key == GROQ_KEY


def test_turning_on_needs_a_working_key_for_the_default_provider(alice):
    with pytest.raises(ValidationError, match="Add a Groq key first"):
        services.set_enabled(actor(alice), True)
    assert not AISettings.objects.exists()
    key = make_key(alice, status=CredentialStatus.INVALID)
    with pytest.raises(ValidationError, match="isn't working"):
        services.set_enabled(actor(alice), True)
    key.status = CredentialStatus.CONNECTED
    key.save()
    assert services.set_enabled(actor(alice), True).enabled
    assert AISettings.objects.get(user=alice).enabled
    assert not services.set_enabled(actor(alice), False).enabled


def test_a_key_for_another_provider_doesnt_turn_on_the_default(alice):
    make_key(alice, provider="anthropic", api_key="sk-ant-" + "x" * 40)
    with pytest.raises(ValidationError, match="Groq"):
        services.set_enabled(actor(alice), True)


OPENCODE_KEY = "sk-" + "o" * 44 + "c0de"


def test_a_key_is_saved_with_the_models_it_offers(alice, fake_keycheck):
    fake_keycheck.live["opencode_go"] = {"minimax-m4", "kimi-k3", "something-else"}
    credential = services.connect_key(actor(alice), "opencode_go", OPENCODE_KEY)
    assert credential.offered_models == ["kimi-k3", "minimax-m4"]  # best first
    fake_keycheck.live["opencode_go"] = {"glm-5.4"}
    services.replace_key(actor(alice), credential, OPENCODE_KEY)
    assert LLMCredential.objects.get().offered_models == ["glm-5.4"]


def test_an_unreadable_model_list_doesnt_stop_a_good_key(alice, fake_keycheck):
    fake_keycheck.live["groq"] = keycheck.Unreachable()
    assert services.connect_key(actor(alice), "groq", GROQ_KEY).offered_models is None
    assert services.model_for(alice, "chat") == ("groq", "openai/gpt-oss-120b")


def test_a_first_key_becomes_the_default_whoever_it_is_from(alice, fake_keycheck):
    """It used to stay Groq, so AI couldn't be turned on with any other first key."""
    services.connect_key(actor(alice), "opencode_go", OPENCODE_KEY)
    assert services.settings_for(alice).provider == "opencode_go"
    assert not services.settings_for(alice).enabled
    assert services.set_enabled(actor(alice), True).enabled


def test_another_key_never_takes_over_by_itself(alice, fake_keycheck):
    make_key(alice)
    make_settings(alice, enabled=True)
    services.connect_key(actor(alice), "opencode_go", OPENCODE_KEY)
    assert services.settings_for(alice).provider == "groq"


def test_use_provider_switches_and_turns_ai_on(alice, fake_keycheck):
    make_key(alice)
    make_key(alice, provider="opencode_go", api_key=OPENCODE_KEY)
    make_settings(alice, enabled=True, task_models={"categorize": "groq:openai/gpt-oss-20b"})
    fake_keycheck.live["opencode_go"] = {"kimi-k3"}
    current = services.use_provider(actor(alice), "opencode_go")
    assert (current.enabled, current.provider) == (True, "opencode_go")
    # A key saved before the list was kept gets it now.
    assert services.model_for(alice, "chat") == ("opencode_go", "kimi-k3")
    # The user's own picks stay.
    assert services.model_for(alice, "categorize") == ("groq", "openai/gpt-oss-20b")


def test_use_provider_needs_a_working_key(alice, bob, fake_keycheck):
    make_key(bob, provider="anthropic", api_key="sk-ant-" + "x" * 40)
    with pytest.raises(ValidationError, match="Add an Anthropic key first"):
        services.use_provider(actor(alice), "anthropic")
    make_key(alice, status=CredentialStatus.INVALID)
    with pytest.raises(ValidationError, match="isn't working"):
        services.use_provider(actor(alice), "groq")
    with pytest.raises(PermissionDenied):
        services.use_provider(actor(bob), "groq", user=alice)
    assert not AISettings.objects.filter(enabled=True).exists()


def test_task_models_save_picks_from_connected_providers(alice):
    make_key(alice)
    make_key(alice, provider="anthropic", api_key="sk-ant-" + "x" * 40)
    current = services.set_task_models(
        actor(alice),
        {
            "chat": "anthropic:claude-sonnet-5-5",
            # The same as automatic today, and still a pick: it holds after a switch.
            "categorize": "groq:openai/gpt-oss-120b",
            "summaries": "",
        },
    )
    assert current.task_models == {
        "chat": "anthropic:claude-sonnet-5-5",
        "categorize": "groq:openai/gpt-oss-120b",
    }
    assert services.model_for(alice, "chat") == ("anthropic", "claude-sonnet-5-5")
    assert services.model_for(alice, "summaries") == ("groq", "openai/gpt-oss-120b")


def test_task_models_refuse_providers_without_a_key(alice):
    make_key(alice)
    with pytest.raises(ValidationError, match="Anthropic"):
        services.set_task_models(actor(alice), {"chat": "anthropic:claude-opus-5-5"})
    with pytest.raises(ValidationError, match="Unknown"):
        services.set_task_models(actor(alice), {"chat": "groq:not-a-model"})
    with pytest.raises(ValidationError, match="Unknown"):
        services.set_task_models(actor(alice), {"mystery": "groq:openai/gpt-oss-20b"})


def test_deleting_the_default_providers_key_turns_ai_off_and_drops_its_picks(alice):
    groq = make_key(alice)
    make_key(alice, provider="anthropic", api_key="sk-ant-" + "x" * 40)
    make_settings(
        alice,
        enabled=True,
        provider="groq",
        task_models={"chat": "anthropic:claude-opus-5-5", "categorize": "groq:openai/gpt-oss-20b"},
    )
    current = services.delete_key(actor(alice), groq)
    assert not LLMCredential.objects.filter(provider="groq").exists()
    assert (current.enabled, current.provider) == (False, "groq")
    assert current.task_models == {"chat": "anthropic:claude-opus-5-5"}


def test_deleting_another_providers_key_keeps_ai_on(alice):
    make_key(alice)
    anthropic = make_key(alice, provider="anthropic", api_key="sk-ant-" + "x" * 40)
    make_settings(alice, enabled=True, task_models={"chat": "anthropic:claude-opus-5-5"})
    current = services.delete_key(actor(alice), anthropic)
    assert current.enabled
    assert current.task_models == {}
    assert services.model_for(alice, "chat") == ("groq", "openai/gpt-oss-120b")


def test_delete_without_settings_saves_none(alice):
    services.delete_key(actor(alice), make_key(alice))
    assert not AISettings.objects.exists()
    assert AuditEvent.objects.filter(user=alice, action="delete").count() == 1


@pytest.mark.parametrize(
    ("staff", "had", "has"),
    [
        (True, 1_000_000, 3_000_000),
        (True, 500_000, 500_000),  # their own choice
        (False, 1_000_000, 1_000_000),  # a friend's own key and money
    ],
)
def test_the_new_default_limit_reaches_only_the_owner_who_had_the_old_one(alice, staff, had, has):
    alice.is_staff = staff
    alice.save()
    current = make_settings(alice, monthly_token_cap=had)
    migration = importlib.import_module("apps.ai.migrations.0015_default_monthly_limit")
    migration.raise_the_owners_limit(global_apps, None)
    current.refresh_from_db()
    assert current.monthly_token_cap == has
    assert AISettings().monthly_token_cap == 3_000_000  # what someone new starts with
