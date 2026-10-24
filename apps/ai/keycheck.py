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
    raise ValueError(f"Unknown provider: {provider}")


def validate(provider, api_key, account_id=""):
    """Returns when the provider accepts the key; raises Rejected or Unreachable."""
    url, headers = _request(provider, api_key, account_id)
    headers = {**headers, "Accept": "application/json", "User-Agent": "budget-app"}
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
