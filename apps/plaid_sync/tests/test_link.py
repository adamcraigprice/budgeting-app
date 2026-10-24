"""Linking an institution: link tokens, the token exchange, account mapping and disconnecting."""

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from apps.banking.models import Account, AccountType
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.plaid_sync import client, mapping, services
from apps.plaid_sync.models import ItemStatus, PlaidItem, Status

from .conftest import CLIENT_ID, CONSENT_EXPIRES, make_credentials, make_item, plaid_account

pytestmark = pytest.mark.django_db


# --- Mapping ---


@pytest.mark.parametrize(
    "plaid_type, subtype, expected",
    [
        ("depository", "checking", AccountType.CHEQUING),
        ("depository", "savings", AccountType.SAVINGS),
        ("depository", "gic", AccountType.SAVINGS),
        ("depository", "cash management", AccountType.SAVINGS),
        ("depository", "hsa", AccountType.SAVINGS),
        ("depository", "prepaid", AccountType.OTHER),
        ("depository", "", AccountType.CHEQUING),
        ("credit", "credit card", AccountType.CREDIT_CARD),
        ("loan", "line of credit", AccountType.LINE_OF_CREDIT),
        ("loan", "home equity", AccountType.LINE_OF_CREDIT),
        ("loan", "student", AccountType.LOAN),
        ("loan", "mortgage", AccountType.LOAN),
        ("investment", "tfsa", AccountType.TFSA),
        ("investment", "fhsa", AccountType.FHSA),
        ("investment", "rrsp", AccountType.RRSP),
        ("investment", "rrif", AccountType.RRSP),
        ("investment", "lira", AccountType.RRSP),
        ("investment", "resp", AccountType.NON_REGISTERED),
        ("investment", "brokerage", AccountType.NON_REGISTERED),
        ("other", "other", AccountType.OTHER),
        ("", "", AccountType.OTHER),
    ],
)
def test_account_type(plaid_type, subtype, expected):
    assert mapping.account_type(plaid_type, subtype) == expected


def test_account_fields():
    fields = mapping.account_fields(plaid_account(mask="1234"), "Tartan Bank")
    assert fields == {
        "name": "Plaid Chequing",
        "type": AccountType.CHEQUING,
        "currency": "CAD",
        "last4": "1234",
        "institution_name": "Tartan Bank",
    }


@pytest.mark.parametrize("mask", ["", "12", "a1b2", "123"])
def test_only_an_exact_four_digit_mask_is_kept(mask):
    assert mapping.account_fields(plaid_account(mask=mask))["last4"] == ""


def test_names_lose_account_numbers():
    account = plaid_account(name="TFSA 1234567890", official_name="")
    assert mapping.account_fields(account)["name"] == "TFSA"
    account = plaid_account(name="", official_name="Card 4500 1234 5678 9012")
    assert mapping.account_fields(account)["name"] == "Card"
    account = plaid_account(name="1234567", official_name="")
    assert mapping.account_fields(account)["name"] == mapping.DEFAULT_NAME


@pytest.mark.parametrize("currency", ["", "EUR", "BTC"])
def test_other_currencies_are_skipped(currency):
    assert mapping.account_fields(plaid_account(currency=currency)) is None


def test_usd_is_kept():
    assert mapping.account_fields(plaid_account(currency="USD"))["currency"] == "USD"


# --- Link tokens ---


def test_link_token_uses_the_users_keys_and_uuid(alice, fake_plaid, settings):
    settings.APP_BASE_URL = "http://localhost:8000"
    credentials = make_credentials(alice)
    assert services.link_token(Actor.for_user(alice), credentials) == "link-sandbox-fake"
    assert fake_plaid.link_tokens == [(CLIENT_ID, str(alice.pk), "")]


def test_link_token_sends_the_webhook_url_on_https(alice, fake_plaid, settings):
    settings.APP_BASE_URL = "https://budget.example.com/"
    services.link_token(Actor.for_user(alice), make_credentials(alice))
    assert fake_plaid.link_tokens[0][2] == "https://budget.example.com/plaid/webhook/"


@pytest.mark.parametrize("status", [Status.SANDBOX_ONLY, Status.INVALID])
def test_link_token_needs_connected_keys(alice, fake_plaid, status):
    credentials = make_credentials(alice, status=status)
    with pytest.raises(ValidationError, match="aren't connected"):
        services.link_token(Actor.for_user(alice), credentials)
    assert fake_plaid.link_tokens == []


@pytest.mark.parametrize(
    "error, message",
    [
        (client.Unreachable(), "Couldn't reach Plaid"),
        (client.PlaidError("INVALID_INPUT", "INVALID_FIELD"), "INVALID_FIELD"),
    ],
)
def test_link_token_errors(alice, fake_plaid, error, message):
    fake_plaid.errors["link_token"] = error
    with pytest.raises(ValidationError, match=message):
        services.link_token(Actor.for_user(alice), make_credentials(alice))


def test_link_token_only_for_your_own_keys(alice, bob, fake_plaid):
    with pytest.raises(PermissionDenied):
        services.link_token(Actor.for_user(bob), make_credentials(alice))
    assert fake_plaid.link_tokens == []


# --- Linking ---


def test_link_item_saves_the_item_and_its_accounts(alice, fake_plaid):
    fake_plaid.accounts = [
        plaid_account("acc-chq"),
        plaid_account("acc-cc", name="Plaid Credit Card", type="credit", subtype="credit card"),
        plaid_account("acc-usd", name="Plaid USD", currency="USD", mask="9876"),
        plaid_account("acc-eur", name="Euro", currency="EUR"),
    ]
    credentials = make_credentials(alice)
    result = services.link_item(Actor.for_user(alice), credentials, "public-sandbox-1")

    assert (result.created, result.skipped, result.error) == (3, 1, "")
    assert fake_plaid.exchanged == [(CLIENT_ID, "public-sandbox-1")]
    item = PlaidItem.objects.get()
    assert item == result.item
    assert item.user == alice and item.credentials == credentials
    assert item.item_id == "item-new-1"
    assert item.access_token == "access-sandbox-new-1"
    assert item.institution_id == "ins_43"
    assert item.institution_name == "Tartan-Dominion Bank of Canada"
    assert item.products == ["investments", "transactions"]
    assert item.consent_expires_at == CONSENT_EXPIRES
    assert item.status == ItemStatus.OK
    assert item.sync_pending is True
    assert fake_plaid.account_calls == [(CLIENT_ID, "access-sandbox-new-1")]

    accounts = {a.plaid_account_id: a for a in Account.objects.for_user(alice)}
    assert set(accounts) == {"acc-chq", "acc-cc", "acc-usd"}
    chequing = accounts["acc-chq"]
    assert chequing.source == "plaid" and chequing.plaid_item == item
    assert (chequing.name, chequing.type, chequing.currency) == (
        "Plaid Chequing",
        "chequing",
        "CAD",
    )
    assert chequing.last4 == "0000"
    assert chequing.institution_name == "Tartan-Dominion Bank of Canada"
    assert accounts["acc-cc"].type == "credit_card"
    assert (accounts["acc-usd"].currency, accounts["acc-usd"].last4) == ("USD", "9876")

    events = AuditEvent.objects.for_user(alice)
    item_events = events.filter(object_type="plaid_sync.plaiditem")
    assert sorted(item_events.values_list("action", flat=True)) == ["create", "update"]
    assert item_events.get(action="create").changes["access_token"] == {"changed": True}
    assert events.filter(object_type="banking.account", action="create").count() == 3


def test_the_item_is_kept_when_its_accounts_dont_load(alice, fake_plaid):
    fake_plaid.errors["accounts"] = client.Unreachable()
    result = services.link_item(Actor.for_user(alice), make_credentials(alice), "public-x")
    assert result.error == services.ACCOUNTS_UNREACHABLE
    assert PlaidItem.objects.get() == result.item
    assert not Account.objects.exists()

    del fake_plaid.errors["accounts"]
    assert services.refresh_accounts(Actor.for_user(alice), result.item) == (1, 0)
    assert Account.objects.get().plaid_item == result.item


@pytest.mark.parametrize(
    "error, message",
    [
        (client.Unreachable(), "Couldn't reach Plaid"),
        (client.PlaidError("INVALID_INPUT", "INVALID_PUBLIC_TOKEN"), "INVALID_PUBLIC_TOKEN"),
    ],
)
def test_a_failed_exchange_saves_nothing(alice, fake_plaid, error, message):
    fake_plaid.errors["exchange"] = error
    with pytest.raises(ValidationError, match=message):
        services.link_item(Actor.for_user(alice), make_credentials(alice), "public-x")
    assert not PlaidItem.objects.exists()
    assert fake_plaid.account_calls == []


def test_link_item_needs_connected_keys(alice, fake_plaid):
    credentials = make_credentials(alice, status=Status.INVALID)
    with pytest.raises(ValidationError):
        services.link_item(Actor.for_user(alice), credentials, "public-x")
    assert fake_plaid.exchanged == []


def test_link_item_only_with_your_own_keys(alice, bob, fake_plaid):
    with pytest.raises(PermissionDenied):
        services.link_item(Actor.for_user(bob), make_credentials(alice), "public-x")
    assert fake_plaid.exchanged == []


def test_refresh_accounts_leaves_mapped_accounts_as_edited(alice, fake_plaid):
    actor = Actor.for_user(alice)
    item = services.link_item(actor, make_credentials(alice), "public-x").item
    account = Account.objects.get()
    account.name = "My chequing"
    account.type = "savings"
    account.save()

    fake_plaid.accounts.append(plaid_account("acc-sav", name="Plaid Saving", subtype="savings"))
    assert services.refresh_accounts(actor, item) == (1, 0)
    account.refresh_from_db()
    assert (account.name, account.type) == ("My chequing", "savings")
    assert Account.objects.filter(plaid_item=item).count() == 2
    assert services.refresh_accounts(actor, item) == (0, 0)


def test_refresh_accounts_errors(alice, fake_plaid):
    item = make_item(make_credentials(alice))
    fake_plaid.errors["accounts"] = client.PlaidError("ITEM_ERROR", "ITEM_LOGIN_REQUIRED")
    with pytest.raises(ValidationError, match="ITEM_LOGIN_REQUIRED"):
        services.refresh_accounts(Actor.for_user(alice), item)


def test_refresh_accounts_only_your_own(alice, bob, fake_plaid):
    item = make_item(make_credentials(alice))
    with pytest.raises(PermissionDenied):
        services.refresh_accounts(Actor.for_user(bob), item)
    assert fake_plaid.account_calls == []


def test_an_account_belongs_to_its_items_owner(alice, bob):
    item = make_item(make_credentials(alice))
    account = Account(user=bob, name="Theirs", type="chequing", plaid_item=item, source="plaid")
    with pytest.raises(ValidationError, match="Plaid item's owner"):
        account.full_clean()


# --- Disconnecting ---


def test_revoke_item_keeps_its_accounts_unlinked(alice, fake_plaid):
    actor = Actor.for_user(alice)
    credentials = make_credentials(alice)
    item = services.link_item(actor, credentials, "public-x").item
    other = make_item(credentials, n=2)

    services.revoke_item(actor, item)

    assert fake_plaid.removed == [(CLIENT_ID, credentials.secret, "access-sandbox-new-1")]
    assert list(PlaidItem.objects.all()) == [other]
    account = Account.objects.get()
    assert account.plaid_item is None and account.source == "plaid"
    assert AuditEvent.objects.filter(action="revoke", object_id=str(item.pk)).exists()


def test_deleting_keys_keeps_linked_accounts(alice, fake_plaid):
    actor = Actor.for_user(alice)
    credentials = make_credentials(alice)
    services.link_item(actor, credentials, "public-x")
    services.delete_credentials(actor, credentials)
    assert not PlaidItem.objects.exists()
    assert Account.objects.get().plaid_item is None


def test_revoke_item_unreachable_keeps_it(alice, fake_plaid):
    item = make_item(make_credentials(alice))
    fake_plaid.remove_errors[item.access_token] = client.Unreachable()
    with pytest.raises(ValidationError, match="Couldn't reach Plaid"):
        services.revoke_item(Actor.for_user(alice), item)
    assert PlaidItem.objects.filter(pk=item.pk).exists()


def test_revoke_item_only_your_own(alice, bob, fake_plaid):
    item = make_item(make_credentials(alice))
    with pytest.raises(PermissionDenied):
        services.revoke_item(Actor.for_user(bob), item)
    assert fake_plaid.removed == []
