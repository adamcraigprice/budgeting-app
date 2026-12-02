"""The thin wrapper around plaid-python. Every call takes the owner's own keys; there is no
global key, and nothing here reads one from settings or the environment. Tests replace `_api`
(the root conftest makes it fail, so no test reaches Plaid)."""

import json
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

import plaid
import urllib3
from plaid.api import plaid_api
from plaid.model.accounts_get_request import AccountsGetRequest
from plaid.model.country_code import CountryCode
from plaid.model.institutions_get_by_id_request import InstitutionsGetByIdRequest
from plaid.model.institutions_get_by_id_request_options import InstitutionsGetByIdRequestOptions
from plaid.model.institutions_get_request import InstitutionsGetRequest
from plaid.model.investments_holdings_get_request import InvestmentsHoldingsGetRequest
from plaid.model.investments_transactions_get_request import InvestmentsTransactionsGetRequest
from plaid.model.investments_transactions_get_request_options import (
    InvestmentsTransactionsGetRequestOptions,
)
from plaid.model.item_get_request import ItemGetRequest
from plaid.model.item_public_token_exchange_request import ItemPublicTokenExchangeRequest
from plaid.model.item_remove_request import ItemRemoveRequest
from plaid.model.link_token_create_request import LinkTokenCreateRequest
from plaid.model.link_token_create_request_user import LinkTokenCreateRequestUser
from plaid.model.link_token_transactions import LinkTokenTransactions
from plaid.model.products import Products
from plaid.model.transactions_sync_request import TransactionsSyncRequest
from plaid.model.transactions_sync_request_options import TransactionsSyncRequestOptions
from plaid.model.webhook_verification_key_get_request import WebhookVerificationKeyGetRequest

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
# Plaid's success rates are shares of 1; the app keeps them to 3 places.
RATE_PLACES = Decimal("0.001")
# /investments/transactions/get's largest page.
INVESTMENTS_PAGE_SIZE = 500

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
class UpdateStatus:
    """When Plaid last got new data from the bank for an item, from /item/get's `status`:
    the last successful and last failed update of transactions and of investments, as aware
    datetimes or None (Plaid hasn't tried, or the item doesn't have that product)."""

    transactions_succeeded_at: datetime | None = None
    transactions_failed_at: datetime | None = None
    investments_succeeded_at: datetime | None = None
    investments_failed_at: datetime | None = None


@dataclass(frozen=True)
class InstitutionStatus:
    """How Plaid's transaction updates from one bank are going for all of Plaid's users, from
    /institutions/get_by_id's `status.transactions_updates`: the share that succeed (a Decimal
    from 0 to 1, to 3 places), Plaid's own summary (HEALTHY, DEGRADED or DOWN) and the refresh
    interval (NORMAL, DELAYED or STOPPED). None or "" for what Plaid doesn't report."""

    success: Decimal | None = None
    status: str = ""
    refresh_interval: str = ""


@dataclass(frozen=True)
class PlaidAccount:
    """The parts of a Plaid account the app keeps. `mask` is at most the last 4 characters of
    the number. `current` and `available` are Plaid's cached balances as Decimals, or None
    (for debt, `current` is the amount owed)."""

    account_id: str
    name: str
    official_name: str
    mask: str
    type: str
    subtype: str
    currency: str
    current: Decimal | None = None
    available: Decimal | None = None


@dataclass(frozen=True)
class PlaidSecurity:
    """A security without its ISIN, CUSIP or SEDOL. `type` is Plaid's (e.g. "mutual fund")."""

    security_id: str
    name: str
    ticker: str
    type: str
    is_cash_equivalent: bool


@dataclass(frozen=True)
class PlaidHolding:
    account_id: str
    security_id: str
    quantity: Decimal
    price: Decimal | None
    value: Decimal
    currency: str
    # What the holding cost in total, when the institution says (Plaid's `cost_basis`).
    cost_basis: Decimal | None = None


@dataclass(frozen=True)
class Holdings:
    """/investments/holdings/get: `account_ids` lists every investment account in the answer,
    including those that now hold nothing."""

    account_ids: list
    securities: list
    holdings: list


@dataclass(frozen=True)
class PlaidInvestmentTransaction:
    """`amount` is in Plaid's sign: positive when cash leaves the account (a buy), negative
    when it comes in (a sale, a contribution)."""

    investment_transaction_id: str
    account_id: str
    security_id: str
    date: date
    name: str
    type: str
    subtype: str
    quantity: Decimal
    price: Decimal | None
    amount: Decimal
    fees: Decimal
    currency: str


@dataclass(frozen=True)
class InvestmentTransactionsPage:
    securities: list
    transactions: list
    total: int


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


@dataclass(frozen=True)
class WebhookKey:
    """A public key Plaid signs webhooks with, as a JWK (EC P-256: `x` and `y`). `expired_at`
    is a Unix time once Plaid has retired the key, else None."""

    kid: str
    alg: str
    kty: str
    crv: str
    x: str
    y: str
    expired_at: int | None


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


def create_update_link_token(credentials, client_user_id, access_token, webhook=""):
    """A link token that opens Link in update mode for an existing item (a new bank login or
    renewed consent). No products: the item keeps the ones it has, and its access token stays
    the same, so there is nothing to exchange afterwards. A webhook URL here replaces the
    item's."""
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
        access_token=access_token,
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


def get_webhook_verification_key(credentials, key_id):
    """The public key with this `kid` from /webhook_verification_key/get, asked for with the
    item owner's keys. Keys are public; only the JWK's fields are kept."""
    request = WebhookVerificationKeyGetRequest(
        client_id=credentials.client_id,
        secret=credentials.secret,
        key_id=key_id,
    )
    key = _call(credentials.environment, "webhook_verification_key_get", request)["key"]
    return WebhookKey(
        kid=key["kid"],
        alg=key["alg"],
        kty=key["kty"],
        crv=key["crv"],
        x=key["x"],
        y=key["y"],
        expired_at=key.get("expired_at"),
    )


def get_accounts(credentials, access_token):
    """The item's institution, products and consent expiry, and its accounts with their cached
    balances, from /accounts/get. Returns (ItemInfo, [PlaidAccount])."""
    request = AccountsGetRequest(
        client_id=credentials.client_id,
        secret=credentials.secret,
        access_token=access_token,
    )
    response = _call(credentials.environment, "accounts_get", request, decimal_json=True)
    item = response["item"]
    expires = item.get("consent_expiration_time")
    info = ItemInfo(
        institution_id=item.get("institution_id") or "",
        institution_name=item.get("institution_name") or "",
        products=sorted(str(product) for product in item.get("products") or []),
        consent_expires_at=datetime.fromisoformat(expires) if expires else None,
    )
    accounts = []
    for account in response["accounts"]:
        balances = account.get("balances") or {}
        accounts.append(
            PlaidAccount(
                account_id=account["account_id"],
                name=account.get("name") or "",
                official_name=account.get("official_name") or "",
                mask=account.get("mask") or "",
                type=account.get("type") or "",
                subtype=account.get("subtype") or "",
                currency=balances.get("iso_currency_code") or "",
                current=_decimal(balances.get("current")),
                available=_decimal(balances.get("available")),
            )
        )
    return info, accounts


def get_update_status(credentials, access_token):
    """When Plaid last updated the item from the bank, from /item/get (free). Plaid answers
    other calls with cached data while these updates fail, so this is how a quietly failing
    item shows. Returns an UpdateStatus."""
    request = ItemGetRequest(
        client_id=credentials.client_id,
        secret=credentials.secret,
        access_token=access_token,
    )
    response = _call(credentials.environment, "item_get", request, decimal_json=True)
    status = response.get("status") or {}
    transactions = status.get("transactions") or {}
    investments = status.get("investments") or {}
    return UpdateStatus(
        transactions_succeeded_at=_datetime(transactions.get("last_successful_update")),
        transactions_failed_at=_datetime(transactions.get("last_failed_update")),
        investments_succeeded_at=_datetime(investments.get("last_successful_update")),
        investments_failed_at=_datetime(investments.get("last_failed_update")),
    )


def get_institution_status(credentials, institution_id):
    """How Plaid's transaction updates from the institution are going across Plaid, from
    /institutions/get_by_id with `include_status` (free). Returns an InstitutionStatus."""
    request = InstitutionsGetByIdRequest(
        client_id=credentials.client_id,
        secret=credentials.secret,
        institution_id=institution_id,
        country_codes=[CountryCode(code) for code in COUNTRY_CODES],
        options=InstitutionsGetByIdRequestOptions(include_status=True),
    )
    response = _call(credentials.environment, "institutions_get_by_id", request, decimal_json=True)
    status = (response.get("institution") or {}).get("status") or {}
    updates = status.get("transactions_updates") or {}
    breakdown = updates.get("breakdown") or {}
    success = breakdown.get("success")
    return InstitutionStatus(
        success=None if success is None else _decimal(success).quantize(RATE_PLACES),
        status=updates.get("status") or "",
        refresh_interval=breakdown.get("refresh_interval") or "",
    )


def _datetime(value):
    return datetime.fromisoformat(value) if value else None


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


def get_holdings(credentials, access_token):
    """The item's investment holdings and their securities, from /investments/holdings/get.
    Returns Holdings."""
    request = InvestmentsHoldingsGetRequest(
        client_id=credentials.client_id,
        secret=credentials.secret,
        access_token=access_token,
    )
    response = _call(
        credentials.environment, "investments_holdings_get", request, decimal_json=True
    )
    return Holdings(
        account_ids=[account["account_id"] for account in response.get("accounts") or []],
        securities=[_security(each) for each in response.get("securities") or []],
        holdings=[
            PlaidHolding(
                account_id=holding["account_id"],
                security_id=holding["security_id"],
                quantity=_decimal(holding.get("quantity")) or Decimal(0),
                price=_decimal(holding.get("institution_price")),
                value=_decimal(holding.get("institution_value")) or Decimal(0),
                currency=holding.get("iso_currency_code") or "",
                cost_basis=_decimal(holding.get("cost_basis")),
            )
            for holding in response.get("holdings") or []
        ],
    )


def get_investment_transactions(credentials, access_token, start_date, end_date, offset=0):
    """One page (up to 500, from `offset`) of the item's investment transactions between two
    dates, from /investments/transactions/get. Returns an InvestmentTransactionsPage whose
    `total` is the count for the whole range."""
    request = InvestmentsTransactionsGetRequest(
        client_id=credentials.client_id,
        secret=credentials.secret,
        access_token=access_token,
        start_date=start_date,
        end_date=end_date,
        options=InvestmentsTransactionsGetRequestOptions(
            count=INVESTMENTS_PAGE_SIZE, offset=offset
        ),
    )
    response = _call(
        credentials.environment, "investments_transactions_get", request, decimal_json=True
    )
    return InvestmentTransactionsPage(
        securities=[_security(each) for each in response.get("securities") or []],
        transactions=[
            PlaidInvestmentTransaction(
                investment_transaction_id=each["investment_transaction_id"],
                account_id=each["account_id"],
                security_id=each.get("security_id") or "",
                date=date.fromisoformat(each["date"]),
                name=each.get("name") or "",
                type=each.get("type") or "",
                subtype=each.get("subtype") or "",
                quantity=_decimal(each.get("quantity")) or Decimal(0),
                price=_decimal(each.get("price")),
                amount=_decimal(each.get("amount")) or Decimal(0),
                fees=_decimal(each.get("fees")) or Decimal(0),
                currency=each.get("iso_currency_code") or "",
            )
            for each in response.get("investment_transactions") or []
        ],
        total=int(response.get("total_investment_transactions") or 0),
    )


def _security(security):
    return PlaidSecurity(
        security_id=security["security_id"],
        name=security.get("name") or "",
        ticker=security.get("ticker_symbol") or "",
        type=security.get("type") or "",
        is_cash_equivalent=bool(security.get("is_cash_equivalent")),
    )


def _decimal(value):
    """A JSON number (already a Decimal or an int with `decimal_json`) as a Decimal."""
    return None if value is None else Decimal(value)
