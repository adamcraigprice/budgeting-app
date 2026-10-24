import html
import re
from pathlib import Path

import pytest
from django.urls import reverse

from apps.ai import data_rules, keycheck
from apps.ai.models import AISettings, LLMCredential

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
    assert "AI is off" in text
    assert "The AI may see:" in text and "The AI never sees:" in text
    for line in (*data_rules.ALLOWED, *data_rules.NEVER, data_rules.NO_TRAINING):
        assert line in text
    # Turning on is offered only once there's a key.
    assert re.search(r'value="on" class="primary" disabled', text)


def test_the_lists_are_the_wording_logged_in_decisions():
    logged = DECISIONS.read_text()
    for line in (*data_rules.ALLOWED, *data_rules.NEVER):
        assert f"- {line}" in logged, line


def test_page_has_every_setup_guide(signed_in):
    text = page_text(signed_in.get(reverse("ai_settings")))
    assert "Zero Data Retention" in text
    assert "Workers AI" in text
    assert "monthly spend limit" in text.lower()
    for provider in ("groq", "cloudflare", "anthropic"):
        assert reverse("ai_key_create", args=[provider]) in text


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
    assert b"account_id" not in response.content


def test_cloudflare_form_asks_for_the_account_id(signed_in):
    response = signed_in.get(reverse("ai_key_create", args=["cloudflare"]))
    assert b'name="account_id"' in response.content


def test_unknown_provider_is_404(signed_in):
    assert signed_in.get(reverse("ai_key_create", args=["openai"])).status_code == 404


def test_add_key_saves_and_reports(signed_in, alice, fake_keycheck):
    response = signed_in.post(
        reverse("ai_key_create", args=["groq"]), {"api_key": GROQ_KEY}, follow=True
    )
    assert response.redirect_chain[-1][0] == reverse("ai_settings")
    assert b"Groq accepted this key." in response.content
    assert LLMCredential.objects.get(user=alice).api_key == GROQ_KEY


def test_add_cloudflare_key(signed_in, alice, fake_keycheck):
    signed_in.post(
        reverse("ai_key_create", args=["cloudflare"]),
        {"api_key": CF_TOKEN, "account_id": CF_ACCOUNT},
    )
    assert fake_keycheck.calls == [("cloudflare", CF_TOKEN, CF_ACCOUNT)]


def test_rejected_key_shows_an_error_and_is_not_echoed(signed_in, fake_keycheck):
    fake_keycheck.outcome["groq"] = keycheck.Rejected()
    response = signed_in.post(reverse("ai_key_create", args=["groq"]), {"api_key": GROQ_KEY})
    assert response.status_code == 200
    assert b"Groq rejected this key" in response.content
    assert GROQ_KEY.encode() not in response.content
    assert not LLMCredential.objects.exists()


def test_badly_formed_key_never_reaches_the_provider(signed_in, fake_keycheck):
    response = signed_in.post(reverse("ai_key_create", args=["groq"]), {"api_key": "short key"})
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


def test_models_page_offers_only_connected_providers(signed_in, alice):
    make_key(alice)
    content = signed_in.get(reverse("ai_models")).content.decode()
    assert "groq:openai/gpt-oss-20b" in content
    assert "anthropic:" not in content and "cloudflare:" not in content


def test_models_page_saves_picks(signed_in, alice):
    make_key(alice)
    make_key(alice, provider="anthropic", api_key="sk-ant-" + "x" * 40)
    response = signed_in.post(
        reverse("ai_models"),
        {"provider": "anthropic", "task_chat": "groq:qwen/qwen3.8-27b"},
        follow=True,
    )
    assert b"Saved your model choices." in response.content
    current = AISettings.objects.get(user=alice)
    assert current.provider == "anthropic"
    assert current.model_for("chat") == ("groq", "qwen/qwen3.8-27b")
    assert current.model_for("categorize") == ("anthropic", "claude-haiku-5-5")
    text = page_text(response)
    assert "Qwen3.8 27B" in text and "Claude Haiku 5.5" in text


def test_models_page_refuses_a_provider_without_a_key(signed_in, alice):
    make_key(alice)
    response = signed_in.post(reverse("ai_models"), {"provider": "anthropic"})
    assert response.status_code == 200
    assert not AISettings.objects.exists()


def test_account_menu_links_to_ai_settings(signed_in):
    assert reverse("ai_settings").encode() in signed_in.get(reverse("home")).content
