"""The thin wrapper around plaid-python. Every call takes the owner's own keys; there is no
global key, and nothing here reads one from settings or the environment. Tests replace `_api`
(the root conftest makes it fail, so no test reaches Plaid)."""

import json
import urllib.request

import plaid
import urllib3
from plaid.api import plaid_api
from plaid.model.country_code import CountryCode
from plaid.model.institutions_get_request import InstitutionsGetRequest
from plaid.model.item_remove_request import ItemRemoveRequest

from .models import Environment, Status

TIMEOUT_SECONDS = 10

HOSTS = {
    Environment.SANDBOX: plaid.Environment.Sandbox,
    Environment.PRODUCTION: plaid.Environment.Production,
}


class Unreachable(Exception):
    """Plaid couldn't be reached, timed out, rate limited us or failed on its side. Nothing
    changed there, so the caller can try again."""


class PlaidError(Exception):
    """Plaid answered with an error (wrong keys, an item it no longer knows). Only Plaid's error
    type and code are kept, never its message or the request."""

    def __init__(self, error_type, code):
        super().__init__(f"{error_type} {code}")
        self.error_type = error_type
        self.code = code


def _api(environment):
    config = plaid.Configuration(host=HOSTS[environment])
    # Honour HTTPS_PROXY/NO_PROXY like most HTTP clients do; plaid-python ignores them.
    proxies = urllib.request.getproxies()
    config.proxy = proxies.get("https")
    config.no_proxy = proxies.get("no")
    config.retries = 1
    return plaid_api.PlaidApi(plaid.ApiClient(config))


def _call(environment, operation, request):
    try:
        return getattr(_api(environment), operation)(request, _request_timeout=TIMEOUT_SECONDS)
    except plaid.ApiException as error:
        try:
            body = json.loads(error.body or "{}")
        except ValueError:
            body = {}
        if error.status == 429 or error.status >= 500 or not body.get("error_code"):
            raise Unreachable from None
        raise PlaidError(body.get("error_type", ""), body["error_code"]) from None
    except (urllib3.exceptions.HTTPError, OSError):
        raise Unreachable from None


def validate(environment, client_id, secret):
    """Checks keys with /institutions/get. Returns connected, sandbox_only (the team has no
    access to this environment yet) or invalid; raises Unreachable."""
    request = InstitutionsGetRequest(
        client_id=client_id,
        secret=secret,
        count=1,
        offset=0,
        country_codes=[CountryCode("CA")],
    )
    try:
        _call(environment, "institutions_get", request)
    except PlaidError as error:
        if error.code == "UNAUTHORIZED_ENVIRONMENT":
            return Status.SANDBOX_ONLY
        return Status.INVALID
    return Status.CONNECTED


def remove_item(credentials, access_token):
    """Revokes an item's access token with /item/remove, using the credentials that made it.
    Raises PlaidError when Plaid refuses (the item is gone or the keys no longer work) and
    Unreachable when it can't answer."""
    request = ItemRemoveRequest(
        client_id=credentials.client_id,
        secret=credentials.secret,
        access_token=access_token,
    )
    _call(credentials.environment, "item_remove", request)
