"""Fixtures for the leak tests: the Plaid and LLM fakes from the apps' own test fixtures, and a
mock HTTP transport under the real provider SDKs, so a test sees the exact bytes a provider
would receive without anything leaving the machine."""

import json

import httpx2
import pytest

from apps.ai import providers
from apps.plaid_sync.tests.conftest import fake_plaid  # noqa: F401 (a fixture)


def chat_completion(text):
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 1761300000,
        "model": "openai/gpt-oss-20b",
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
    }


def anthropic_message(text):
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": text}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 20, "output_tokens": 9},
    }


class Wire:
    """Answers every provider request with `text` in that provider's format and keeps each
    request (method, URL, headers and body)."""

    def __init__(self):
        self.text = '{"ok": true}'
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        if request.url.host == "api.anthropic.com":
            return httpx2.Response(200, json=anthropic_message(self.text))
        return httpx2.Response(200, json=chat_completion(self.text))

    @property
    def bodies(self):
        return [json.loads(request.content) for request in self.requests]


@pytest.fixture
def wire(monkeypatch):
    holder = Wire()
    monkeypatch.setattr(
        providers, "_http_client", lambda: httpx2.Client(transport=httpx2.MockTransport(holder))
    )
    return holder
