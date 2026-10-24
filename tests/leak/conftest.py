"""Fixtures for the leak tests: the Plaid and LLM fakes from the apps' own test fixtures, and a
mock HTTP transport under the real provider SDKs, so a test sees the exact bytes a provider
would receive without anything leaving the machine."""

import json

import httpx2
import pytest

from apps.ai import providers
from apps.plaid_sync.tests.conftest import fake_plaid  # noqa: F401 (a fixture)


def chat_completion(text, tool_calls=()):
    message = {"role": "assistant", "content": text}
    if tool_calls:
        message = {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    # Real providers' IDs are long opaque tokens.
                    "id": f"fc_8f14e45fceea167a5a36dedd4bea2543{index:04d}",
                    "type": "function",
                    "function": {"name": name, "arguments": json.dumps(arguments)},
                }
                for index, (name, arguments) in enumerate(tool_calls)
            ],
        }
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 1761300000,
        "model": "openai/gpt-oss-20b",
        "choices": [
            {
                "index": 0,
                "message": message,
                "finish_reason": "tool_calls" if tool_calls else "stop",
            }
        ],
        "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
    }


def anthropic_message(text, tool_calls=()):
    content = [{"type": "text", "text": text}] if text else []
    content += [
        {
            "type": "tool_use",
            "id": f"toolu_01A09q90qw90lq917835lq9{index:04d}",
            "name": name,
            "input": arguments,
        }
        for index, (name, arguments) in enumerate(tool_calls)
    ]
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": content,
        "stop_reason": "tool_use" if tool_calls else "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 20, "output_tokens": 9},
    }


class Wire:
    """Answers every provider request in that provider's format and keeps each request
    (method, URL, headers and body). Answers come from `script` first, in order (a string is
    a text answer, a list of (tool name, arguments) is a round of tool calls), then `text`."""

    def __init__(self):
        self.text = '{"ok": true}'
        self.script = []
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        answer = self.script.pop(0) if self.script else self.text
        text, calls = (answer, ()) if isinstance(answer, str) else ("", answer)
        if request.url.host == "api.anthropic.com":
            return httpx2.Response(200, json=anthropic_message(text, calls))
        return httpx2.Response(200, json=chat_completion(text, calls))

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
