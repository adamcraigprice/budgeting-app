import io
import json
import urllib.error

import pytest

from apps.ai import keycheck

from .conftest import ANTHROPIC_KEY, CF_ACCOUNT, CF_TOKEN, GROQ_KEY

# Captured at import, before the root conftest replaces `_get` for every test.
REAL_GET = keycheck._get


@pytest.fixture
def answer(monkeypatch):
    """Fakes `_get`: set `answer.status`/`answer.body`; `answer.requests` records (url, headers)."""

    class Answer:
        status = 200
        body = b'{"data": []}'
        error = None
        requests = []

        def __call__(self, url, headers):
            self.requests.append((url, headers))
            if self.error:
                raise self.error
            return self.status, self.body

    fake = Answer()
    fake.requests = []
    monkeypatch.setattr(keycheck, "_get", fake)
    return fake


def test_groq_lists_models_with_the_users_key(answer):
    keycheck.validate("groq", GROQ_KEY)
    url, headers = answer.requests[0]
    assert url == "https://api.groq.com/openai/v1/models"
    assert headers["Authorization"] == f"Bearer {GROQ_KEY}"


def test_cloudflare_lists_models_in_the_users_account(answer):
    answer.body = json.dumps({"success": True, "result": []}).encode()
    keycheck.validate("cloudflare", CF_TOKEN, CF_ACCOUNT)
    url, headers = answer.requests[0]
    assert url == (
        f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT}/ai/models/search?per_page=1"
    )
    assert headers["Authorization"] == f"Bearer {CF_TOKEN}"


def test_anthropic_lists_models_with_the_users_key(answer):
    keycheck.validate("anthropic", ANTHROPIC_KEY)
    url, headers = answer.requests[0]
    assert url == "https://api.anthropic.com/v1/models?limit=1"
    assert headers["x-api-key"] == ANTHROPIC_KEY
    assert headers["anthropic-version"] == "2023-06-01"
    assert "Authorization" not in headers


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.parametrize("provider", ["groq", "anthropic", "cloudflare"])
def test_refused_keys_are_rejected(answer, provider, status):
    answer.status = status
    with pytest.raises(keycheck.Rejected):
        keycheck.validate(provider, GROQ_KEY, CF_ACCOUNT)


@pytest.mark.parametrize("status", [400, 404])
def test_cloudflare_rejects_an_account_id_that_isnt_the_tokens(answer, status):
    answer.status = status
    with pytest.raises(keycheck.Rejected):
        keycheck.validate("cloudflare", CF_TOKEN, CF_ACCOUNT)


def test_cloudflare_success_false_is_rejected(answer):
    answer.body = json.dumps({"success": False, "errors": [{"code": 10000}]}).encode()
    with pytest.raises(keycheck.Rejected):
        keycheck.validate("cloudflare", CF_TOKEN, CF_ACCOUNT)


@pytest.mark.parametrize("status", [404, 429, 500, 503])
def test_other_answers_are_unreachable_not_rejected(answer, status):
    answer.status = status
    with pytest.raises(keycheck.Unreachable):
        keycheck.validate("groq", GROQ_KEY)


def test_network_failure_is_unreachable(answer):
    answer.error = keycheck.Unreachable()
    with pytest.raises(keycheck.Unreachable):
        keycheck.validate("anthropic", ANTHROPIC_KEY)


def test_get_turns_http_errors_into_a_status(monkeypatch):
    def refuse(request, timeout):
        assert timeout == keycheck.TIMEOUT
        assert request.get_header("Authorization") == "Bearer k"
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, io.BytesIO(b""))

    monkeypatch.setattr(keycheck.urllib.request, "urlopen", refuse)
    assert REAL_GET("https://example.invalid/", {"Authorization": "Bearer k"}) == (401, b"")


def test_get_turns_network_errors_into_unreachable(monkeypatch):
    def down(request, timeout):
        raise urllib.error.URLError("no route")

    monkeypatch.setattr(keycheck.urllib.request, "urlopen", down)
    with pytest.raises(keycheck.Unreachable):
        REAL_GET("https://example.invalid/", {})
