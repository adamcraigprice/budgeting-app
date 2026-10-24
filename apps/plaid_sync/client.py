"""The thin wrapper around plaid-python. Every call takes the owner's own keys; there is no
global key, and nothing here reads one from settings or the environment. Tests replace `_api`
(the root conftest makes it fail, so no test reaches Plaid)."""

import json
import urllib.request
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import plaid
import urllib3
from plaid.api import plaid_api
from plaid.model.accounts_get_request import AccountsGetRequest
from plaid.model.country_code import CountryCode
from plaid.model.institutions_get_request import InstitutionsGetRequest
from plaid.model.item_public_token_exchange_request import ItemPublicTokenExchangeRequest
from plaid.model.item_remove_request import ItemRemoveRequest
from plaid.model.link_token_create_request import LinkTokenCreateRequest
from plaid.model.link_token_create_request_user import LinkTokenCreateRequestUser
from plaid.model.link_token_transactions import LinkTokenTransactions
from plaid.model.products import Products
from plaid.model.transactions_sync_request import TransactionsSyncRequest
from plaid.model.transactions_sync_request_options import TransactionsSyncRequestOptions

from .models import Environment, Status

TIMEOUT_SECONDS = 10

CLIENT_NAME = "Budget"
COUNTRY_CODES = ["CA"]
# Plaid's default is 90 days and can't be extended without linking again.
DAYS_REQUESTED = 730
PRODUCTS = ["transactions"]
# Added where the institution supports it; Link doesn't fail where it doesn't.
OPTIONAL_PRODUCTS = ["investments"]
# /transactions/sync's largest page.
SYNC_PAGE_SIZE = 500

HOSTS = {
    Environment.SANDBOX: plaid.Environment.Sandbox,
    Environment.PRODUCTION: plaid.Environment.Production,
}


@dataclass(frozen=True)
class LinkedItem:
    item_id: str
    access_token: str


@dataclass(frozen=True)
class ItemInfo:
    institution_id: str
    institution_name: str
    products: list
    consent_expires_at: object  # an aware datetime, or None


@dataclass(frozen=True)
class PlaidAccount:
    """The parts of a Plaid account the app keeps. Plaid's balances arrive with the balances
    task; `mask` is at most the last 4 characters of the number."""

    account_id: str
    name: str
    official_name: str
    mask: str
    type: str
    subtype: str
    currency: str


@dataclass(frozen=True)
class SyncedTransaction:
    """The parts of a Plaid transaction the app keeps. `amount` is a Decimal in Plaid's sign
    (positive is money out). `description` is the bank's own text when Plaid has it, else
    Plaid's name; identifiers are stripped later, before anything is saved. Location, payment
    details, counterparties and the account owner never leave this module."""

    transaction_id: str
    account_id: str
    date: date
    amount: Decimal
    currency: str
    pending: bool
    pending_transaction_id: str
    description: str
    merchant_name: str
    category_primary: str
    category_detailed: str
    category_confidence: str


@dataclass(frozen=True)
class SyncPage:
    """One page of /transactions/sync. `removed` lists transaction IDs."""

    added: list
    modified: list
    removed: list
    next_cursor: str
    has_more: bool
    update_status: str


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


def _call(environment, operation, request, *, decimal_json=False):
    """Calls Plaid. With `decimal_json`, returns the answer's JSON with every number that has a
    fraction as a Decimal, since plaid-python's models would turn amounts into floats."""
    try:
        options = {"_preload_content": False} if decimal_json else {}
        response = getattr(_api(environment), operation)(
            request, _request_timeout=TIMEOUT_SECONDS, **options
        )
        if decimal_json:
            return json.loads(response.data, parse_float=Decimal)
        return response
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


def create_link_token(credentials, client_user_id, webhook=""):
    """A link token for Plaid Link, made with the owner's keys. `client_user_id` is our user's
    UUID, never an email or name."""
    fields = {}
    if webhook:
        fields["webhook"] = webhook
    request = LinkTokenCreateRequest(
        client_id=credentials.client_id,
        secret=credentials.secret,
        client_name=CLIENT_NAME,
        language="en",
        country_codes=[CountryCode(code) for code in COUNTRY_CODES],
        user=LinkTokenCreateRequestUser(client_user_id=client_user_id),
        products=[Products(product) for product in PRODUCTS],
        optional_products=[Products(product) for product in OPTIONAL_PRODUCTS],
        transactions=LinkTokenTransactions(days_requested=DAYS_REQUESTED),
        **fields,
    )
    return _call(credentials.environment, "link_token_create", request)["link_token"]


def exchange_public_token(credentials, public_token):
    """Swaps Link's one-time public token for the item's access token."""
    request = ItemPublicTokenExchangeRequest(
        client_id=credentials.client_id,
        secret=credentials.secret,
        public_token=public_token,
    )
    response = _call(credentials.environment, "item_public_token_exchange", request)
    return LinkedItem(item_id=response["item_id"], access_token=response["access_token"])


def get_accounts(credentials, access_token):
    """The item's institution, products and consent expiry, and its accounts, from
    /accounts/get. Returns (ItemInfo, [PlaidAccount])."""
    request = AccountsGetRequest(
        client_id=credentials.client_id,
        secret=credentials.secret,
        access_token=access_token,
    )
    response = _call(credentials.environment, "accounts_get", request).to_dict()
    item = response["item"]
    info = ItemInfo(
        institution_id=item.get("institution_id") or "",
        institution_name=item.get("institution_name") or "",
        products=sorted(str(product) for product in item.get("products") or []),
        consent_expires_at=item.get("consent_expiration_time"),
    )
    accounts = [
        PlaidAccount(
            account_id=account["account_id"],
            name=account.get("name") or "",
            official_name=account.get("official_name") or "",
            mask=account.get("mask") or "",
            type=str(account.get("type") or ""),
            subtype=str(account.get("subtype") or ""),
            currency=(account.get("balances") or {}).get("iso_currency_code") or "",
        )
        for account in response["accounts"]
    ]
    return info, accounts


def sync_transactions(credentials, access_token, cursor=""):
    """One page of the item's changes since `cursor` (from the start when empty), from
    /transactions/sync. Returns a SyncPage."""
    fields = {"cursor": cursor} if cursor else {}
    request = TransactionsSyncRequest(
        client_id=credentials.client_id,
        secret=credentials.secret,
        access_token=access_token,
        count=SYNC_PAGE_SIZE,
        options=TransactionsSyncRequestOptions(
            include_original_description=True, include_personal_finance_category=True
        ),
        **fields,
    )
    response = _call(credentials.environment, "transactions_sync", request, decimal_json=True)
    return SyncPage(
        added=[_synced(each) for each in response.get("added") or []],
        modified=[_synced(each) for each in response.get("modified") or []],
        removed=[each["transaction_id"] for each in response.get("removed") or []],
        next_cursor=response["next_cursor"],
        has_more=bool(response.get("has_more")),
        update_status=response.get("transactions_update_status") or "",
    )


def _synced(transaction):
    category = transaction.get("personal_finance_category") or {}
    return SyncedTransaction(
        transaction_id=transaction["transaction_id"],
        account_id=transaction["account_id"],
        date=date.fromisoformat(transaction["date"]),
        amount=Decimal(transaction["amount"]),
        currency=transaction.get("iso_currency_code") or "",
        pending=bool(transaction.get("pending")),
        pending_transaction_id=transaction.get("pending_transaction_id") or "",
        description=transaction.get("original_description") or transaction.get("name") or "",
        merchant_name=transaction.get("merchant_name") or "",
        category_primary=category.get("primary") or "",
        category_detailed=category.get("detailed") or "",
        category_confidence=category.get("confidence_level") or "",
    )
