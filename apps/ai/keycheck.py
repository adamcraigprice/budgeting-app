"""Checks a user's own LLM key with its provider before it's saved, by listing models (no
tokens spent, no prompt sent). This is not an LLM call, so it doesn't go through the gateway,
and it uses only the standard library (no provider SDK). Every check uses the key it's given;
nothing here reads a key from settings or the environment. Tests replace `_get` (the root
conftest makes it fail, so no test reaches a provider)."""

import json
import urllib.error
import urllib.parse
import urllib.request

from . import routing

TIMEOUT = 10

GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"
WORKERS_AI_MODELS_URL = (
    "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/models/search"
)
ANTHROPIC_MODELS_URL = "https://api.anthropic.com/v1/models"
ANTHROPIC_VERSION = "2023-06-01"
# OpenCode Go's model list (its Go docs, read 2026-12-22). It answers 401 for a key it doesn't
# know and 403 for a key without a Go subscription, so both are a refused key.
OPENCODE_GO_MODELS_URL = "https://opencode.ai/inference/go/v1/models"
# OpenCode asks clients to name themselves rather than send a generic SDK name.
USER_AGENT = "copia/1.0"

# Statuses that mean the provider refused the key. Cloudflare also answers 400 or 404 for an
# account ID that isn't the key's.
REJECTED_STATUSES = {401, 403}
WORKERS_AI_REJECTED_STATUSES = {400, 401, 403, 404}


class Unreachable(Exception):
    """The provider didn't give an answer about the key (network, timeout, 429 or 5xx)."""


class Rejected(Exception):
    """The provider refused the key."""


def _get(url, headers):
    """(status, body) for a GET (the one place that reaches the network; tests replace it)."""
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, b""
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise Unreachable from error


def _request(provider, api_key, account_id):
    if provider == routing.GROQ:
        return GROQ_MODELS_URL, {"Authorization": f"Bearer {api_key}"}
    if provider == routing.CLOUDFLARE:
        url = WORKERS_AI_MODELS_URL.format(account_id=urllib.parse.quote(account_id, safe=""))
        return url + "?per_page=1", {"Authorization": f"Bearer {api_key}"}
    if provider == routing.ANTHROPIC:
        headers = {"x-api-key": api_key, "anthropic-version": ANTHROPIC_VERSION}
        return ANTHROPIC_MODELS_URL + "?limit=1", headers
    if provider == routing.OPENCODE_GO:
        return OPENCODE_GO_MODELS_URL, {"Authorization": f"Bearer {api_key}"}
    raise ValueError(f"Unknown provider: {provider}")


def validate(provider, api_key, account_id=""):
    """Returns when the provider accepts the key; raises Rejected or Unreachable."""
    url, headers = _request(provider, api_key, account_id)
    headers = {**headers, "Accept": "application/json", "User-Agent": USER_AGENT}
    status, body = _get(url, headers)
    rejected = WORKERS_AI_REJECTED_STATUSES if provider == routing.CLOUDFLARE else REJECTED_STATUSES
    if status in rejected:
        raise Rejected
    if status != 200:
        raise Unreachable
    if provider == routing.CLOUDFLARE:
        # Cloudflare answers {"success": false, ...} for some refusals with a 200.
        try:
            success = json.loads(body or b"{}").get("success", True)
        except (ValueError, AttributeError):
            raise Unreachable from None
        if success is False:
            raise Rejected


def offered_models(provider, api_key, account_id=""):
    """Which of the app's models (routing.MODELS) this key's own list has, best first; None when
    the list couldn't be read. The key was just accepted, so that isn't an error."""
    try:
        live = list_models(provider, api_key, account_id)
    except (Rejected, Unreachable):
        return None
    return [model.id for model in routing.MODELS[provider] if model.id in live]


def _ids(provider, body):
    data = json.loads(body or b"{}")
    if provider == routing.CLOUDFLARE:
        return [model.get("name", "") for model in data.get("result") or []]
    return [model.get("id", "") for model in data.get("data") or []]


def list_models(provider, api_key, account_id=""):
    """The model IDs the provider offers this key right now; raises Rejected or Unreachable
    like `validate`."""
    url, headers = _request(provider, api_key, account_id)
    headers = {**headers, "Accept": "application/json", "User-Agent": USER_AGENT}
    if provider == routing.ANTHROPIC:
        url = url.replace("?limit=1", "?limit=1000")
    pages = range(1, 11) if provider == routing.CLOUDFLARE else range(1, 2)
    rejected = WORKERS_AI_REJECTED_STATUSES if provider == routing.CLOUDFLARE else REJECTED_STATUSES
    found = set()
    for page in pages:
        page_url = url.replace("?per_page=1", f"?per_page=100&page={page}")
        status, body = _get(page_url, headers)
        if status in rejected:
            raise Rejected
        if status != 200:
            raise Unreachable
        try:
            ids = _ids(provider, body)
        except (ValueError, AttributeError):
            raise Unreachable from None
        found.update(i for i in ids if i)
        if len(ids) < 100:
            break
    return found
