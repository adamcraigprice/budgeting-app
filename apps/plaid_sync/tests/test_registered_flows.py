"""A registered account whose bank shares no investment activity with Plaid (the CIBC TFSA):
contribution room counts its synced transactions through `registered_flow`."""

from datetime import date
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.banking.models import Account
from apps.core.audit import Actor
from apps.core.timebudget import TimeBudget
from apps.plaid_sync import sync
from apps.plaid_sync.client import PlaidError
from apps.plaid_sync.models import HoldingsStatus
from apps.planning.contributions import Book
from apps.planning.models import ContributionRoom
from apps.transactions.models import RegisteredFlow, Transaction

from .conftest import make_credentials, make_item, sync_page, synced

THIS_YEAR = timezone.localdate().year
DAY = date(THIS_YEAR, 1, 15)


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


@pytest.fixture
def item(alice):
    return make_item(make_credentials(alice))


def linked(item, plaid_account_id, kind, name):
    return Account.objects.create(
        user=item.user,
        name=name,
        type=kind,
        currency="CAD",
        source="plaid",
        plaid_item=item,
        plaid_account_id=plaid_account_id,
        institution_name="CIBC",
    )


@pytest.fixture
def tfsa(item):
    return linked(item, "acc-tfsa", "tfsa", "CIBC TFSA")


@pytest.fixture
def chequing(item):
    return linked(item, "acc-chq", "chequing", "CIBC Chequing")


def row(transaction_id, account_id, amount, description, primary, detailed, day=DAY):
    """A synced row (Plaid's sign: positive is money out)."""
    return synced(
        transaction_id=transaction_id,
        account_id=account_id,
        date=day,
        amount=Decimal(amount),
        description=description,
        merchant_name="",
        category_primary=primary,
        category_detailed=detailed,
    )


def run(fake_plaid, item, *rows):
    fake_plaid.holdings = PlaidError("ITEM_ERROR", "PRODUCTS_NOT_SUPPORTED")
    fake_plaid.sync_pages = [sync_page(added=list(rows))]
    sync.sync_item(Actor.system(), item, TimeBudget(60))


def flow(transaction_id):
    return Transaction.objects.get(plaid_transaction_id=transaction_id).registered_flow


def test_synced_tfsa_deposits_and_withdrawals_count_without_investment_activity(
    fake_plaid, alice, item, tfsa, chequing
):
    ContributionRoom.objects.create(user=alice, kind="tfsa", year=THIS_YEAR, room=Decimal("7000"))
    run(
        fake_plaid,
        item,
        # Moved from chequing on the same item: the two halves are linked as a transfer.
        row(
            "t-out",
            "acc-chq",
            "1000.00",
            "TRANSFER TO TFSA",
            "TRANSFER_OUT",
            "TRANSFER_OUT_ACCOUNT_TRANSFER",
        ),
        row(
            "t-in",
            "acc-tfsa",
            "-1000.00",
            "TRANSFER FROM CHEQUING",
            "TRANSFER_IN",
            "TRANSFER_IN_ACCOUNT_TRANSFER",
        ),
        # Paid in from another bank.
        row("dep", "acc-tfsa", "-500.00", "DEPOSIT", "TRANSFER_IN", "TRANSFER_IN_DEPOSIT"),
        row(
            "ret",
            "acc-tfsa",
            "-250.00",
            "TFSA CONTRIBUTION",
            "TRANSFER_IN",
            "TRANSFER_IN_INVESTMENT_AND_RETIREMENT_FUNDS",
        ),
        # Earned inside the TFSA: never a contribution.
        row("int", "acc-tfsa", "-12.34", "INTEREST", "INCOME", "INCOME_INTEREST_EARNED"),
        row("div", "acc-tfsa", "-8.00", "DIVIDEND", "INCOME", "INCOME_DIVIDENDS"),
        # Taken out.
        row("wd", "acc-tfsa", "300.00", "WITHDRAWAL", "TRANSFER_OUT", "TRANSFER_OUT_WITHDRAWAL"),
    )
    item.refresh_from_db()
    assert item.holdings_status == HoldingsStatus.UNAVAILABLE
    assert not tfsa.investment_transactions.exists()
    pair = Transaction.objects.get(plaid_transaction_id="t-in")
    assert pair.transfer_pair == Transaction.objects.get(plaid_transaction_id="t-out")
    assert [flow(t) for t in ("t-in", "dep", "ret")] == [RegisteredFlow.CONTRIBUTION] * 3
    assert [flow(t) for t in ("int", "div", "t-out")] == [RegisteredFlow.NONE] * 3
    assert flow("wd") == RegisteredFlow.WITHDRAWAL

    current = Book(alice, DAY)["tfsa"].current
    assert (current.contributed, current.withdrawn) == (Decimal("1750.00"), Decimal("300.00"))
    assert current.left == Decimal("5250.00")


def test_a_move_between_two_tfsas_is_neither(fake_plaid, alice, item, tfsa):
    linked(item, "acc-tfsa-2", "tfsa", "Other TFSA")
    run(
        fake_plaid,
        item,
        row(
            "a", "acc-tfsa-2", "400.00", "TRANSFER", "TRANSFER_OUT", "TRANSFER_OUT_ACCOUNT_TRANSFER"
        ),
        row("b", "acc-tfsa", "-400.00", "TRANSFER", "TRANSFER_IN", "TRANSFER_IN_ACCOUNT_TRANSFER"),
    )
    assert (flow("a"), flow("b")) == (RegisteredFlow.NONE, RegisteredFlow.NONE)
    current = Book(alice, DAY)["tfsa"].current
    assert (current.contributed, current.withdrawn) == (Decimal("0"), Decimal("0"))


def test_account_page_says_contributions_come_from_transactions(
    fake_plaid, signed_in, alice, item, tfsa
):
    run(
        fake_plaid,
        item,
        row("dep", "acc-tfsa", "-500.00", "DEPOSIT", "TRANSFER_IN", "TRANSFER_IN_DEPOSIT"),
    )
    body = signed_in.get(tfsa.get_absolute_url()).content.decode()
    assert "counted from this account's transactions" in body
    assert f"?account={tfsa.pk}" in body
    # No "Contributions in this account: none yet" when Plaid reports no activity at all.
    assert "Contributions in this account" not in body
