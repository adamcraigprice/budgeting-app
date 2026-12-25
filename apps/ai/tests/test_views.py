import html
from pathlib import Path

import pytest
from django.urls import reverse

from apps.ai import data_rules, keycheck
from apps.ai.models import AISettings, LLMCredential, Provider
from apps.core import navigation

from .conftest import CF_ACCOUNT, CF_TOKEN, GROQ_KEY, NEW_GROQ_KEY, make_key, make_settings

pytestmark = pytest.mark.django_db

DECISIONS = Path(__file__).resolve().parents[3] / "docs" / "decisions.md"


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


def page_text(response):
    return html.unescape(response.content.decode())


def test_page_shows_ai_off_by_default_and_the_exact_lists(signed_in):
    response = signed_in.get(reverse("ai_settings"))
    assert response.status_code == 200
    text = page_text(response)
    assert "No AI is connected yet." in text
    assert "The AI may see:" in text and "The AI never sees:" in text
    for line in (*data_rules.ALLOWED, *data_rules.NEVER, data_rules.NO_TRAINING):
        assert line in text
    # Nothing to turn on or switch to without a key.
    assert reverse("ai_use") not in text and reverse("ai_toggle") not in text


def test_the_lists_are_the_wording_logged_in_decisions():
    logged = DECISIONS.read_text()
    for line in (*data_rules.ALLOWED, *data_rules.NEVER):
        assert f"- {line}" in logged, line


def test_without_a_key_the_page_has_one_connect_button(signed_in):
    text = keys_card(page_text(signed_in.get(reverse("ai_settings"))))
    assert text.count(reverse("ai_key_connect")) == 1
    assert "Connect your AI" in text
    for provider in ("groq", "cloudflare", "anthropic", "opencode_go"):
        assert reverse("ai_key_create", args=[provider]) not in text


OPENCODE_KEY = "sk-" + "o" * 44 + "c0de"


def keys_card(text):
    main = text.split("</main>")[0]
    return main.split('id="ai-keys"')[1].split('id="ai-models"')[0]


def test_a_saved_key_says_what_it_runs_and_can_be_replaced_or_deleted(signed_in, alice):
    credential = make_key(alice)
    make_settings(alice, enabled=True)
    card = keys_card(page_text(signed_in.get(reverse("ai_settings"))))
    assert "In use" in card and "Runs everything with GPT-OSS 120B." in card
    assert reverse("ai_key_replace", args=[credential.pk]) in card
    assert reverse("ai_key_delete", args=[credential.pk]) in card
    # The key in use needs no button to use it.
    assert reverse("ai_use") not in card


def test_the_keys_come_before_everything_else(signed_in, alice):
    make_key(alice)
    text = page_text(signed_in.get(reverse("ai_settings")))
    order = [text.index(f'id="{name}"') for name in ("ai-keys", "ai-models", "ai-data")]
    assert order == sorted(order)


def test_each_provider_without_a_key_has_its_own_add_button(signed_in, alice):
    """With a key saved, how to add another one isn't a hunt (ISSUE-17)."""
    make_key(alice)
    card = keys_card(page_text(signed_in.get(reverse("ai_settings"))))
    assert "Add an OpenCode Go key" in card and "Add an Anthropic key" in card
    assert "Add a Cloudflare Workers AI key" in card and "Add a Groq key" not in card
    assert reverse("ai_key_create", args=["opencode_go"]) in card


def test_switching_keys_is_one_press(signed_in, alice, fake_keycheck):
    make_key(alice)
    make_key(alice, provider="opencode_go", api_key=OPENCODE_KEY)
    make_settings(alice, enabled=True)
    card = keys_card(page_text(signed_in.get(reverse("ai_settings"))))
    assert "Switch to OpenCode Go" in card and "Saved, not in use." in card
    response = signed_in.post(reverse("ai_use"), {"provider": "opencode_go"}, follow=True)
    text = page_text(response)
    assert "The AI now uses your OpenCode Go key, with GLM-5.4." in text
    assert "Answers come from <strong>GLM-5.4</strong> with your OpenCode Go key." in text
    assert "Switch to Groq" in text
    assert AISettings.objects.get(user=alice).provider == "opencode_go"


def test_switching_says_which_picks_stay(signed_in, alice, fake_keycheck):
    make_key(alice)
    make_key(alice, provider="opencode_go", api_key=OPENCODE_KEY)
    make_settings(alice, enabled=True, task_models={"categorize": "groq:openai/gpt-oss-20b"})
    response = signed_in.post(reverse("ai_use"), {"provider": "opencode_go"}, follow=True)
    text = page_text(response)
    assert "Your own picks stay: Category suggestions (GPT-OSS 20B)." in text
    assert "Runs category suggestions with GPT-OSS 20B." in text  # what Groq still does


def test_with_ai_off_a_saved_key_turns_it_on(signed_in, alice, fake_keycheck):
    make_key(alice)
    text = page_text(signed_in.get(reverse("ai_settings")))
    assert "AI is off and nothing is sent" in text and "Turn on with Groq" in text
    signed_in.post(reverse("ai_use"), {"provider": "groq"})
    assert AISettings.objects.get(user=alice).enabled


def test_switching_needs_your_own_working_key(signed_in, alice, bob):
    make_key(bob, provider="anthropic", api_key="sk-ant-" + "x" * 40)
    response = signed_in.post(reverse("ai_use"), {"provider": "anthropic"}, follow=True)
    assert b"Add an Anthropic key first" in response.content
    assert signed_in.post(reverse("ai_use"), {"provider": "openai"}).status_code == 404
    assert signed_in.get(reverse("ai_use")).status_code == 405
    assert not AISettings.objects.exists()


def test_a_broken_key_in_use_is_said_at_the_top(signed_in, alice):
    make_key(alice, status="invalid")
    make_key(alice, provider="opencode_go", api_key=OPENCODE_KEY)
    make_settings(alice, enabled=True)
    card = keys_card(page_text(signed_in.get(reverse("ai_settings"))))
    assert "Your Groq key stopped working, so AI features can't answer." in card
    assert "or switch to another key" in card and "Switch to OpenCode Go" in card
    assert "Not working" in card


def test_a_refused_key_isnt_the_end_when_the_chat_uses_another(signed_in, alice):
    """The chat goes to Cloudflare anyway, and the page said the AI can't answer (ISSUE-907)."""
    make_key(alice, status="invalid")
    make_key(alice, provider="cloudflare", api_key=CF_TOKEN, account_id=CF_ACCOUNT)
    make_settings(alice, enabled=True)
    card = keys_card(page_text(signed_in.get(reverse("ai_settings"))))
    assert "can't answer" not in card and "with your Cloudflare Workers AI key" in card
    # What does run on the refused key is said with it.
    assert (
        "Groq no longer accepts this key, so category suggestions, tidier merchant names and "
        "check-ins and monthly summaries wait. Replace it." in card
    )


def test_the_other_free_key_says_it_takes_over(signed_in, alice):
    make_key(alice)
    make_key(alice, provider="cloudflare", api_key=CF_TOKEN, account_id=CF_ACCOUNT)
    make_settings(alice, enabled=True, provider="cloudflare")
    card = keys_card(page_text(signed_in.get(reverse("ai_settings"))))
    assert "Takes over when Cloudflare Workers AI's daily limit runs out." in card


def test_connect_button_hides_once_every_provider_has_a_key(signed_in, alice):
    for provider, key, account in (
        ("groq", GROQ_KEY, ""),
        ("cloudflare", CF_TOKEN, CF_ACCOUNT),
        ("anthropic", "sk-ant-api03-" + "k" * 80 + "wxyz", ""),
        ("opencode_go", "sk-" + "o" * 44 + "c0de", ""),
    ):
        make_key(alice, provider=provider, api_key=key, account_id=account)
    text = keys_card(page_text(signed_in.get(reverse("ai_settings"))))
    assert reverse("ai_key_connect") not in text and "Add another key" not in text
    response = signed_in.get(reverse("ai_key_connect"))
    assert response.url == reverse("ai_settings")


def test_connect_page_has_a_dropdown_of_every_provider_and_every_guide(signed_in):
    response = signed_in.get(reverse("ai_key_connect"))
    assert response.status_code == 200
    text = page_text(response)
    assert '<select name="provider"' in text
    for value, label in (
        ("groq", "Groq (free, recommended)"),
        ("cloudflare", "Cloudflare Workers AI (free)"),
        ("anthropic", "Anthropic (paid)"),
        ("opencode_go", "OpenCode Go (subscription)"),
    ):
        assert f'value="{value}"' in text and label in text
    assert 'value="groq" selected' in text
    assert "Zero Data Retention" in text and "Workers AI" in text
    assert "monthly spend limit" in text.lower() and "Use balance" in text
    assert 'type="password"' in text and 'name="account_id"' in text
    assert "js/ai_connect.js" in text


def test_connect_page_offers_only_providers_without_a_key(signed_in, alice):
    make_key(alice)
    text = page_text(signed_in.get(reverse("ai_key_connect")))
    assert 'value="groq"' not in text
    assert 'value="cloudflare" selected' in text


def test_the_provider_url_opens_the_connect_page_with_it_picked(signed_in):
    text = page_text(signed_in.get(reverse("ai_key_create", args=["opencode_go"])))
    assert 'value="opencode_go" selected' in text


def test_the_palette_opens_each_providers_form_with_it_picked(signed_in):
    """Searching "opencode" used to open the form on Groq, so the key went to Groq."""
    links = {c["label"]: c for c in navigation.commands() if "/ai/keys/new/" in c["url"]}
    for provider in Provider:
        name = provider.label.removesuffix(" Workers AI")
        link = links.pop(f"Add your {name} key")
        assert f'value="{provider.value}" selected' in page_text(signed_in.get(link["url"]))
        for other in links.values():
            assert name.lower() not in f"{other['label']} {other['words']}".lower()
    assert list(links) == ["Add an AI key"]


def test_a_key_cut_short_is_said_to_be_too_short(signed_in, alice, fake_keycheck):
    url = reverse("ai_key_connect")
    text = page_text(signed_in.post(url, {"provider": "groq", "api_key": "gsk_abc123"}))
    assert "That looks too short. Copy the whole key and paste it again." in text
    assert "letters, digits, dashes" not in text and "gsk_abc123" not in text
    text = page_text(signed_in.post(url, {"provider": "groq", "api_key": "gsk abc"}))
    assert "letters, digits, dashes" in text and "too short" not in text
    assert fake_keycheck.calls == [] and not LLMCredential.objects.exists()
    make_key(alice)
    replace = reverse("ai_key_replace", args=[LLMCredential.objects.get(user=alice).pk])
    assert "too short" in page_text(signed_in.post(replace, {"api_key": "gsk_abc123"}))


def test_connect_opencode_go_key(signed_in, alice, fake_keycheck):
    key = "sk-" + "o" * 44 + "c0de"
    response = signed_in.post(
        reverse("ai_key_connect"),
        {"provider": "opencode_go", "api_key": key, "account_id": CF_ACCOUNT},
        follow=True,
    )
    assert b"OpenCode Go accepted this key." in response.content
    saved = LLMCredential.objects.get(user=alice)
    assert (saved.provider, saved.api_key, saved.account_id) == ("opencode_go", key, "")
    assert fake_keycheck.calls == [("opencode_go", key, "")]


def test_connect_and_use_it_switches_to_the_new_key(signed_in, alice, fake_keycheck):
    make_key(alice)
    make_settings(alice, enabled=True)
    url = reverse("ai_key_create", args=["opencode_go"])
    page = page_text(signed_in.get(url))
    assert "Connect and use it" in page and "Connect, keep using Groq" in page
    assert "Your Groq key stays saved either way" in page and "The AI never sees:" in page
    sent = {"provider": "opencode_go", "api_key": OPENCODE_KEY, "use": "now"}
    text = page_text(signed_in.post(url, sent, follow=True))
    assert "OpenCode Go accepted this key. The AI now uses your OpenCode Go key" in text
    assert AISettings.objects.get(user=alice).provider == "opencode_go"


def test_connect_can_keep_the_key_in_use(signed_in, alice, fake_keycheck):
    make_key(alice)
    make_settings(alice, enabled=True)
    sent = {"provider": "opencode_go", "api_key": OPENCODE_KEY, "use": "later"}
    signed_in.post(reverse("ai_key_connect"), sent)
    assert LLMCredential.objects.filter(user=alice).count() == 2
    assert AISettings.objects.get(user=alice).provider == "groq"


def test_connecting_a_first_key_turns_ai_on_only_when_asked(signed_in, alice, fake_keycheck):
    page = page_text(signed_in.get(reverse("ai_key_connect")))
    assert "Connect, leave the AI off" in page and "also turns the AI on" in page
    sent = {"provider": "opencode_go", "api_key": OPENCODE_KEY, "use": "later"}
    signed_in.post(reverse("ai_key_connect"), sent)
    current = AISettings.objects.get(user=alice)
    assert (current.enabled, current.provider) == (False, "opencode_go")


def test_a_key_with_none_of_the_apps_models_warns(signed_in, alice, fake_keycheck):
    fake_keycheck.live["opencode_go"] = {"something-else"}
    sent = {"provider": "opencode_go", "api_key": OPENCODE_KEY, "use": "now"}
    text = page_text(signed_in.post(reverse("ai_key_connect"), sent, follow=True))
    assert "None of the models Copia uses are in this key's list" in text


def test_an_account_id_typed_for_another_provider_is_dropped(signed_in, alice, fake_keycheck):
    key = "sk-" + "o" * 44 + "c0de"
    signed_in.post(
        reverse("ai_key_connect"),
        {"provider": "opencode_go", "api_key": key, "account_id": "zzz"},
    )
    assert LLMCredential.objects.get(user=alice).account_id == ""
    assert fake_keycheck.calls == [("opencode_go", key, "")]


def test_connect_cloudflare_needs_its_account_id(signed_in, fake_keycheck):
    response = signed_in.post(
        reverse("ai_key_connect"), {"provider": "cloudflare", "api_key": CF_TOKEN}
    )
    assert response.status_code == 200
    assert b"Cloudflare needs your account ID." in response.content
    assert fake_keycheck.calls == []


def test_connect_refuses_a_provider_that_already_has_a_key(signed_in, alice, fake_keycheck):
    make_key(alice)
    response = signed_in.post(
        reverse("ai_key_connect"), {"provider": "groq", "api_key": NEW_GROQ_KEY}
    )
    assert response.status_code == 200
    assert fake_keycheck.calls == []
    assert LLMCredential.objects.get(user=alice).api_key == GROQ_KEY


def test_opencode_go_rejection_names_the_go_subscription(signed_in, fake_keycheck):
    fake_keycheck.outcome["opencode_go"] = keycheck.Rejected()
    response = signed_in.post(
        reverse("ai_key_connect"),
        {"provider": "opencode_go", "api_key": "sk-" + "o" * 44 + "c0de"},
    )
    assert b"no Go subscription" in response.content
    assert not LLMCredential.objects.exists()


def test_page_shows_only_hints_of_your_own_keys(signed_in, alice, bob):
    make_key(alice)
    make_key(bob, api_key="gsk_" + "b" * 48 + "9999")
    text = page_text(signed_in.get(reverse("ai_settings")))
    assert "…1234" in text
    assert GROQ_KEY not in text
    assert "…9999" not in text
    assert reverse("ai_models") in text


def test_add_key_page_has_the_guide_and_a_password_field(signed_in):
    response = signed_in.get(reverse("ai_key_create", args=["groq"]))
    assert response.status_code == 200
    assert b'type="password"' in response.content
    assert b"Zero Data Retention" in response.content
    assert b'value="groq" selected' in response.content


def test_cloudflare_form_asks_for_the_account_id(signed_in):
    response = signed_in.get(reverse("ai_key_create", args=["cloudflare"]))
    assert b'name="account_id"' in response.content
    assert b'value="cloudflare" selected' in response.content


def test_unknown_provider_is_404(signed_in):
    assert signed_in.get(reverse("ai_key_create", args=["openai"])).status_code == 404


def test_add_key_saves_and_reports(signed_in, alice, fake_keycheck):
    response = signed_in.post(
        reverse("ai_key_create", args=["groq"]),
        {"provider": "groq", "api_key": GROQ_KEY},
        follow=True,
    )
    assert response.redirect_chain[-1][0] == reverse("ai_settings")
    assert b"Groq accepted this key." in response.content
    assert LLMCredential.objects.get(user=alice).api_key == GROQ_KEY


def test_add_cloudflare_key(signed_in, alice, fake_keycheck):
    signed_in.post(
        reverse("ai_key_create", args=["cloudflare"]),
        {"provider": "cloudflare", "api_key": CF_TOKEN, "account_id": CF_ACCOUNT},
    )
    assert fake_keycheck.calls == [("cloudflare", CF_TOKEN, CF_ACCOUNT)]


def test_rejected_key_shows_an_error_and_is_not_echoed(signed_in, fake_keycheck):
    fake_keycheck.outcome["groq"] = keycheck.Rejected()
    response = signed_in.post(
        reverse("ai_key_create", args=["groq"]), {"provider": "groq", "api_key": GROQ_KEY}
    )
    assert response.status_code == 200
    assert b"Groq rejected this key" in response.content
    assert GROQ_KEY.encode() not in response.content
    assert not LLMCredential.objects.exists()


def test_badly_formed_key_never_reaches_the_provider(signed_in, fake_keycheck):
    response = signed_in.post(
        reverse("ai_key_create", args=["groq"]), {"provider": "groq", "api_key": "short key"}
    )
    assert response.status_code == 200
    assert fake_keycheck.calls == []


def test_add_page_redirects_to_replace_when_a_key_exists(signed_in, alice):
    credential = make_key(alice)
    response = signed_in.get(reverse("ai_key_create", args=["groq"]))
    assert response.url == reverse("ai_key_replace", args=[credential.pk])


def test_replace_key(signed_in, alice, fake_keycheck):
    credential = make_key(alice)
    page = signed_in.get(reverse("ai_key_replace", args=[credential.pk]))
    assert b"\xe2\x80\xa61234" in page.content and GROQ_KEY.encode() not in page.content
    signed_in.post(reverse("ai_key_replace", args=[credential.pk]), {"api_key": NEW_GROQ_KEY})
    assert LLMCredential.objects.get(pk=credential.pk).api_key == NEW_GROQ_KEY


def test_delete_key_confirms_then_turns_ai_off(signed_in, alice):
    credential = make_key(alice)
    make_settings(alice, enabled=True)
    url = reverse("ai_key_delete", args=[credential.pk])
    assert b"turns off" in signed_in.get(url).content
    response = signed_in.post(url, follow=True)
    assert b"AI is off until" in response.content
    assert not LLMCredential.objects.exists()
    assert not AISettings.objects.get(user=alice).enabled


def test_toggle_on_needs_a_key(signed_in, alice):
    response = signed_in.post(reverse("ai_toggle"), {"enabled": "on"}, follow=True)
    assert b"Add a Groq key first" in response.content
    assert not AISettings.objects.exists()


def test_toggle_on_and_off(signed_in, alice):
    make_key(alice)
    response = signed_in.post(reverse("ai_toggle"), {"enabled": "on"}, follow=True)
    assert b"AI is on." in response.content
    assert AISettings.objects.get(user=alice).enabled
    signed_in.post(reverse("ai_toggle"), {"enabled": "off"})
    assert not AISettings.objects.get(user=alice).enabled


def test_toggle_only_takes_posts(signed_in):
    assert signed_in.get(reverse("ai_toggle")).status_code == 405


def test_models_page_needs_a_key(signed_in):
    response = signed_in.get(reverse("ai_models"))
    assert response.url == reverse("ai_settings")


def test_advanced_offers_each_connected_keys_models_with_automatic_first(signed_in, alice):
    make_key(alice)
    make_settings(alice, enabled=True)
    text = page_text(signed_in.get(reverse("ai_models")))
    assert "Automatic (GPT-OSS 120B, Groq)" in text
    assert "GPT-OSS 120B (best)" in text and "GPT-OSS 20B (lighter, faster)" in text
    assert "groq:openai/gpt-oss-20b" in text
    assert "anthropic:" not in text and "cloudflare:" not in text
    # Only tasks a call uses: a choice for the others would do nothing.
    assert 'name="task_chat"' in text and 'name="task_scenarios"' not in text


def test_advanced_offers_only_models_the_key_has(signed_in, alice):
    make_key(alice, provider="opencode_go", api_key=OPENCODE_KEY, offered_models=["kimi-k3"])
    make_settings(alice, enabled=True, provider="opencode_go")
    text = page_text(signed_in.get(reverse("ai_models")))
    assert "Automatic (Kimi K3, OpenCode Go)" in text and "Kimi K3 (best)" in text
    assert "GLM-5.4" not in text


def test_advanced_saves_picks_and_the_settings_list_them(signed_in, alice):
    make_key(alice)
    make_key(alice, provider="anthropic", api_key="sk-ant-" + "x" * 40)
    make_settings(alice, enabled=True, provider="anthropic")
    text = page_text(signed_in.get(reverse("ai_settings")))
    assert "Automatic: every task uses the best model your key offers." in text
    response = signed_in.post(
        reverse("ai_models"), {"task_categorize": "groq:openai/gpt-oss-20b"}, follow=True
    )
    text = page_text(response)
    assert "Saved your model choices." in text
    current = AISettings.objects.get(user=alice)
    assert (current.provider, current.task_models) == (
        "anthropic",
        {"categorize": "groq:openai/gpt-oss-20b"},
    )
    assert "You picked a model for 1 task." in text
    assert "Category suggestions: GPT-OSS 20B" in text


def test_advanced_reset_puts_every_task_on_automatic(signed_in, alice):
    make_key(alice)
    make_settings(alice, enabled=True, task_models={"chat": "groq:qwen/qwen3.8-27b"})
    assert "Use the best model for everything" in page_text(signed_in.get(reverse("ai_models")))
    signed_in.post(reverse("ai_models"), {"reset": "1", "task_chat": "groq:qwen/qwen3.8-27b"})
    assert AISettings.objects.get(user=alice).task_models == {}


def test_a_pick_whose_key_broke_is_said_to_be_automatic(signed_in, alice):
    make_key(alice)
    make_key(alice, provider="anthropic", api_key="sk-ant-" + "x" * 40, status="invalid")
    make_settings(alice, enabled=True, task_models={"chat": "anthropic:claude-opus-5-5"})
    text = page_text(signed_in.get(reverse("ai_settings")))
    assert "The model you picked for Chat answers isn't available with your keys now" in text


def test_advanced_refuses_a_model_without_a_key(signed_in, alice):
    make_key(alice)
    response = signed_in.post(reverse("ai_models"), {"task_chat": "anthropic:claude-opus-5-5"})
    assert response.status_code == 200
    assert not AISettings.objects.exists()


def test_account_menu_links_to_ai_settings(signed_in):
    assert reverse("ai_settings").encode() in signed_in.get(reverse("home")).content
