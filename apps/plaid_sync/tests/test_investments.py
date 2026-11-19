from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.utils import timezone

from apps.banking.models import (
    Account,
    BalanceSnapshot,
    HoldingSnapshot,
    InvestmentTransaction,
    Security,
)
from apps.core.audit import Actor
from apps.core.timebudget import TimeBudget
from apps.plaid_sync import client, investments, services, sync
from apps.plaid_sync.models import HoldingsStatus, ItemStatus

from .conftest import (
    holdings,
    investment_page,
    make_credentials,
    make_item,
    plaid_account,
    plaid_holding,
    plaid_investment,
    plaid_security,
)
from .test_sync import StepClock


@pytest.fixture
def item(alice):
    item = make_item(make_credentials(alice))
    item.products = ["investments", "transactions"]
    item.save()
    return item


def linked(item, plaid_account_id, type, currency="CAD", name=None):
    return Account.objects.create(
        user=item.user,
        name=name or type,
        type=type,
        currency=currency,
        source="plaid",
        plaid_item=item,
        plaid_account_id=plaid_account_id,
    )


@pytest.fixture
def tfsa(item):
    return linked(item, "acc-tfsa", "tfsa")


def run(item, budget=None, actor=None):
    return sync.sync_item(actor or Actor.system(), item, budget or TimeBudget(60))


# Balances


def test_sync_records_todays_balances(fake_plaid, item):
    chequing = linked(item, "acc-chq", "chequing")
    card = linked(item, "acc-card", "credit_card")
    savings = linked(item, "acc-sav", "savings")
    fake_plaid.accounts = [
        plaid_account("acc-chq", current=Decimal("1200.505"), available=Decimal("1100")),
        # Debt: Plaid's current balance is the amount owed.
        plaid_account("acc-card", type="credit", current=Decimal("350.25"), available=500),
        # A cash account with no current balance falls back to available.
        plaid_account("acc-sav", available=Decimal("80")),
    ]
    result = run(item)
    today = timezone.localdate()
    balances = {
        snapshot.account_id: (snapshot.date, snapshot.balance, snapshot.source)
        for snapshot in BalanceSnapshot.objects.all()
    }
    assert balances == {
        chequing.pk: (today, Decimal("1200.50"), "plaid"),
        card.pk: (today, Decimal("350.25"), "plaid"),
        savings.pk: (today, Decimal("80.00"), "plaid"),
    }
    assert result.balances == 3
    assert "balances for 3 accounts" in result.summary()
    assert result.changed is False


def test_debt_without_a_current_balance_never_uses_available_credit(fake_plaid, item):
    linked(item, "acc-card", "credit_card")
    fake_plaid.accounts = [plaid_account("acc-card", type="credit", available=Decimal(500))]
    assert run(item).balances == 0
    assert not BalanceSnapshot.objects.exists()


def test_balances_skip_unmapped_accounts_and_other_currencies(fake_plaid, item):
    linked(item, "acc-usd", "chequing", currency="USD")
    fake_plaid.accounts = [
        plaid_account("acc-usd", currency="CAD", current=Decimal(10)),
        plaid_account("acc-unknown", current=Decimal(10)),
    ]
    assert run(item).balances == 0
    assert not BalanceSnapshot.objects.exists()


def test_a_later_sync_the_same_day_replaces_the_balance(fake_plaid, item):
    linked(item, "acc-chq", "chequing")
    fake_plaid.accounts = [plaid_account("acc-chq", current=Decimal(100))]
    run(item)
    fake_plaid.accounts = [plaid_account("acc-chq", current=Decimal(90))]
    run(item)
    assert list(BalanceSnapshot.objects.values_list("balance", flat=True)) == [Decimal("90.00")]


def test_sync_updates_the_items_products_and_consent(fake_plaid, alice):
    item = make_item(make_credentials(alice))
    run(item)
    item.refresh_from_db()
    assert item.products == ["investments", "transactions"]
    assert item.consent_expires_at == fake_plaid.info.consent_expires_at


def test_sync_doesnt_add_accounts(fake_plaid, item):
    fake_plaid.accounts = [plaid_account("acc-new", current=Decimal(10))]
    run(item)
    assert not Account.objects.exists()


def test_loading_accounts_records_their_balances(alice, fake_plaid):
    fake_plaid.accounts = [plaid_account(current=Decimal("42.10"))]
    result = services.link_item(Actor.for_user(alice), make_credentials(alice), "public-x")
    snapshot = BalanceSnapshot.objects.get()
    assert snapshot.account.plaid_item == result.item
    assert (snapshot.balance, snapshot.source) == (Decimal("42.10"), "plaid")


@pytest.mark.parametrize(
    ("error", "status", "text"),
    [
        (client.Unreachable(), ItemStatus.OK, sync.UNREACHABLE),
        (client.PlaidError("ITEM_ERROR", "ITEM_LOGIN_REQUIRED"), ItemStatus.LOGIN_REQUIRED, ""),
    ],
)
def test_failed_balances_stop_the_sync(fake_plaid, item, error, status, text):
    fake_plaid.errors["accounts"] = error
    result = run(item)
    assert text in result.error
    assert fake_plaid.sync_calls == fake_plaid.holdings_calls == []
    item.refresh_from_db()
    assert item.status == status


# Holdings


def test_holdings_snapshot_with_cleaned_securities(fake_plaid, item, tfsa):
    fake_plaid.holdings = holdings(
        securities=[
            plaid_security(),
            plaid_security("sec-gic", name="GIC 1234567890 2027", ticker="", type="fixed income"),
            plaid_security("sec-cash", name="Cash", ticker="CUR:CAD", type="cash"),
        ],
        rows=[
            plaid_holding(),
            plaid_holding(
                security_id="sec-gic", quantity=Decimal(1), price=None, value=Decimal(1000)
            ),
            plaid_holding(security_id="sec-cash", quantity=Decimal(5), value=Decimal(5)),
        ],
    )
    result = run(item)
    assert result.holdings == 1
    assert "holdings for 1 account" in result.summary()
    rows = {row.security.ticker or row.security.name: row for row in HoldingSnapshot.objects.all()}
    vfv = rows["VFV.TO"]
    assert (vfv.date, vfv.account, vfv.currency) == (timezone.localdate(), tfsa, "CAD")
    assert (vfv.quantity, vfv.price, vfv.value) == (
        Decimal("10.5"),
        Decimal("150.25"),
        Decimal("1577.62"),
    )
    assert rows["GIC 2027"].price is None
    gic = Security.objects.get(plaid_security_id="sec-gic")
    assert (gic.name, gic.type, gic.user) == ("GIC 2027", "fixed_income", item.user)
    assert Security.objects.get(plaid_security_id="sec-cash").type == "cash"


def test_a_later_refresh_the_same_day_replaces_the_holdings(fake_plaid, item, tfsa):
    fake_plaid.holdings = holdings(
        securities=[plaid_security(), plaid_security("sec-xeqt", ticker="XEQT.TO")],
        rows=[plaid_holding(), plaid_holding(security_id="sec-xeqt")],
    )
    run(item)
    # XEQT sold, VFV bought more.
    fake_plaid.holdings = holdings(rows=[plaid_holding(quantity=Decimal(20))])
    run(item)
    assert list(HoldingSnapshot.objects.values_list("security__ticker", "quantity")) == [
        ("VFV.TO", Decimal(20))
    ]
    assert Security.objects.count() == 2


def test_an_account_that_now_holds_nothing_loses_todays_holdings(fake_plaid, item, tfsa):
    fake_plaid.holdings = holdings()
    run(item)
    fake_plaid.holdings = holdings(rows=[])
    assert run(item).holdings == 1
    assert not HoldingSnapshot.objects.exists()


def test_earlier_days_holdings_stay(fake_plaid, item, tfsa):
    fake_plaid.holdings = holdings()
    run(item)
    HoldingSnapshot.objects.update(date=date(2026, 1, 1))
    run(item)
    assert sorted(HoldingSnapshot.objects.values_list("date", flat=True)) == [
        date(2026, 1, 1),
        timezone.localdate(),
    ]


def test_lots_of_one_security_are_added_together(fake_plaid, item, tfsa):
    fake_plaid.holdings = holdings(
        rows=[plaid_holding(), plaid_holding(quantity=Decimal("1.5"), value=Decimal("225.375"))]
    )
    run(item)
    row = HoldingSnapshot.objects.get()
    assert (row.quantity, row.value) == (Decimal(12), Decimal("1803.00"))
    assert row.book_cost is None


def test_cost_basis_becomes_the_book_cost(fake_plaid, item, tfsa):
    fake_plaid.holdings = holdings(
        rows=[
            plaid_holding(cost_basis=Decimal("1400.004")),
            plaid_holding(quantity=Decimal("1.5"), value=Decimal(225), cost_basis=Decimal(200)),
        ]
    )
    run(item)
    assert HoldingSnapshot.objects.get().book_cost == Decimal("1600.00")


def test_a_lot_without_cost_basis_leaves_the_book_cost_unknown(fake_plaid, item, tfsa):
    fake_plaid.holdings = holdings(
        rows=[plaid_holding(cost_basis=Decimal(1400)), plaid_holding(quantity=Decimal(1))]
    )
    run(item)
    assert HoldingSnapshot.objects.get().book_cost is None


def test_a_refresh_clears_a_book_cost_plaid_no_longer_gives(fake_plaid, item, tfsa):
    fake_plaid.holdings = holdings(rows=[plaid_holding(cost_basis=Decimal(1400))])
    run(item)
    fake_plaid.holdings = holdings(rows=[plaid_holding()])
    run(item)
    assert HoldingSnapshot.objects.get().book_cost is None


def test_holdings_skip_other_currencies_unknown_securities_and_unmapped_accounts(
    fake_plaid, item, tfsa
):
    fake_plaid.holdings = holdings(
        account_ids=["acc-tfsa", "acc-unknown"],
        rows=[
            plaid_holding(currency="EUR"),
            plaid_holding(security_id="sec-missing"),
            plaid_holding("acc-unknown"),
        ],
    )
    result = run(item)
    assert result.holdings == 1
    assert result.skipped == 2
    assert not HoldingSnapshot.objects.exists()


def test_usd_holdings_in_a_cad_account(fake_plaid, item, tfsa):
    fake_plaid.holdings = holdings(rows=[plaid_holding(currency="USD")])
    run(item)
    assert HoldingSnapshot.objects.get().currency == "USD"


def test_items_without_investments_skip_them(fake_plaid, item, tfsa):
    fake_plaid.info = fake_plaid.info.__class__(
        **(vars(fake_plaid.info) | {"products": ["transactions"]})
    )
    result = run(item)
    assert result.caught_up is True
    assert fake_plaid.holdings_calls == fake_plaid.investment_calls == []


# Investment transactions


def test_first_read_covers_two_years_with_our_sign(fake_plaid, item, tfsa):
    fake_plaid.investment_pages = [
        investment_page(
            [
                plaid_investment(),
                plaid_investment(
                    "inv-2",
                    security_id="",
                    name="CONTRIBUTION REF 123456789",
                    type="cash",
                    subtype="contribution",
                    quantity=Decimal(0),
                    price=None,
                    amount=Decimal(-500),
                    fees=Decimal(0),
                ),
            ]
        )
    ]
    result = run(item)
    today = timezone.localdate()
    (_, _, start, end, offset), *_ = fake_plaid.investment_calls
    assert (start, end, offset) == (today - timedelta(days=730), today, 0)
    assert (result.investments_added, result.caught_up) == (2, True)
    assert "2 new investment transactions" in result.summary()
    assert result.changed is True

    buy = InvestmentTransaction.objects.get(plaid_investment_transaction_id="inv-1")
    assert (buy.account, buy.date, buy.type, buy.security.ticker) == (
        tfsa,
        date(2026, 10, 1),
        "buy",
        "VFV.TO",
    )
    assert (buy.amount, buy.fees, buy.quantity, buy.price) == (
        Decimal("-1504.99"),
        Decimal("4.99"),
        Decimal(10),
        Decimal(150),
    )
    assert buy.is_contribution is False
    contribution = InvestmentTransaction.objects.get(plaid_investment_transaction_id="inv-2")
    assert (contribution.amount, contribution.security) == (Decimal(500), None)
    assert contribution.is_contribution is True
    assert contribution.description == "CONTRIBUTION REF"
    item.refresh_from_db()
    assert item.investments_synced_through == today


def test_descriptions_are_encrypted(fake_plaid, item, tfsa):
    fake_plaid.investment_pages = [investment_page([plaid_investment()])]
    run(item)
    with connection.cursor() as cursor:
        cursor.execute("SELECT description FROM banking_investmenttransaction")
        (stored,) = cursor.fetchone()
    assert "VFV" not in stored


@pytest.mark.parametrize(
    ("account_type", "type", "subtype", "expected"),
    [
        ("tfsa", "cash", "contribution", True),
        ("rrsp", "cash", "deposit", True),
        ("fhsa", "cash", "deposit", True),
        ("tfsa", "cash", "dividend", False),
        ("tfsa", "transfer", "transfer", False),
        ("non_registered", "cash", "deposit", False),
    ],
)
def test_contributions(account_type, type, subtype, expected):
    account = Account(type=account_type)
    row = plaid_investment(type=type, subtype=subtype)
    assert investments.is_contribution(account, row) is expected


def test_later_reads_start_a_week_before_the_last_one(fake_plaid, item, tfsa):
    item.investments_synced_through = date(2026, 10, 10)
    item.save()
    run(item)
    assert fake_plaid.investment_calls[0][2] == date(2026, 10, 3)


def test_rows_are_saved_once_by_plaids_id(fake_plaid, item, tfsa):
    fake_plaid.investment_pages = [
        investment_page([plaid_investment()]),
        investment_page([plaid_investment(amount=Decimal("1505.99"))]),
    ]
    run(item)
    result = run(item)
    assert result.investments_added == 0
    assert InvestmentTransaction.objects.get().amount == Decimal("-1505.99")


def test_pages_follow_the_offset(fake_plaid, item, tfsa):
    fake_plaid.investment_pages = [
        investment_page([plaid_investment("inv-1"), plaid_investment("inv-2")], total=3),
        investment_page([plaid_investment("inv-3")], total=3),
    ]
    result = run(item)
    assert [call[4] for call in fake_plaid.investment_calls] == [0, 2]
    assert result.investments_added == 3


def test_out_of_time_keeps_the_range_for_next_time(fake_plaid, item, tfsa):
    fake_plaid.investment_pages = [
        investment_page([plaid_investment("inv-1")], total=2),
        investment_page([plaid_investment("inv-2")], total=2),
    ]
    # Each clock read moves 10s on: a 25s budget allows the transactions page and one
    # investments page.
    result = run(item, TimeBudget(25, clock=StepClock(10)))
    assert (result.investments_added, result.caught_up) == (1, False)
    assert sync.OUT_OF_TIME in result.summary()
    item.refresh_from_db()
    assert item.investments_synced_through is None

    fake_plaid.investment_pages = [
        investment_page([plaid_investment("inv-1"), plaid_investment("inv-2")])
    ]
    result = run(item)
    assert (result.investments_added, result.caught_up) == (1, True)
    assert InvestmentTransaction.objects.count() == 2


def test_transactions_skip_unmapped_accounts_and_other_currencies(fake_plaid, item, tfsa):
    fake_plaid.investment_pages = [
        investment_page(
            [
                plaid_investment("inv-1", account_id="acc-unknown"),
                plaid_investment("inv-2", currency="EUR"),
                plaid_investment("inv-3", type="unknown"),
                plaid_investment("inv-4", currency="USD"),
            ]
        )
    ]
    result = run(item)
    assert (result.investments_added, result.skipped) == (1, 3)
    assert InvestmentTransaction.objects.get().currency == "USD"


@pytest.mark.parametrize("code", sorted(investments.NOTHING_YET))
def test_nothing_to_read_yet_isnt_an_error(fake_plaid, item, tfsa, code):
    fake_plaid.holdings = client.PlaidError("ITEM_ERROR", code)
    result = run(item)
    assert (result.error, result.caught_up) == ("", True)
    item.refresh_from_db()
    assert item.status == ItemStatus.OK


@pytest.mark.parametrize(
    ("error", "status", "text"),
    [
        (client.Unreachable(), ItemStatus.OK, sync.UNREACHABLE),
        (client.PlaidError("ITEM_ERROR", "INTERNAL_ERROR"), ItemStatus.ERROR, "INTERNAL_ERROR"),
    ],
)
def test_investment_failures(fake_plaid, item, tfsa, error, status, text):
    fake_plaid.investment_pages = [error]
    result = run(item)
    assert text in result.error
    item.refresh_from_db()
    assert item.status == status
    assert item.investments_synced_through is None


def test_a_failed_transactions_sync_skips_investments(fake_plaid, item, tfsa):
    fake_plaid.sync_pages = [client.Unreachable()]
    run(item)
    assert fake_plaid.holdings_calls == []


def test_only_the_owner_can_sync_investments(alice, bob, fake_plaid, item):
    with pytest.raises(PermissionDenied):
        investments.sync_investments(Actor.for_user(bob), item, TimeBudget(60))
    assert fake_plaid.holdings_calls == []


def test_holdings_leave_cash_accounts_that_hold_nothing(fake_plaid, item, tfsa):
    linked(item, "acc-chq", "chequing")
    linked(item, "acc-cash-like", "savings")
    fake_plaid.holdings = holdings(
        account_ids=["acc-tfsa", "acc-chq", "acc-cash-like"],
        rows=[plaid_holding("acc-cash-like")],
    )
    result = run(item)
    assert result.holdings == 2
    assert HoldingSnapshot.objects.filter(account__plaid_account_id="acc-chq").count() == 0
    assert HoldingSnapshot.objects.filter(account__plaid_account_id="acc-cash-like").count() == 1


# Holdings status


def status_of(item):
    item.refresh_from_db()
    return item.holdings_status


def test_status_starts_unknown_and_becomes_ok_after_holdings(fake_plaid, item, tfsa):
    assert status_of(item) == HoldingsStatus.UNKNOWN
    run(item)
    assert status_of(item) == HoldingsStatus.OK


@pytest.mark.parametrize("code", ["PRODUCTS_NOT_SUPPORTED", "ADDITIONAL_CONSENT_REQUIRED"])
def test_unsupported_holdings_mark_the_item_unavailable(fake_plaid, item, tfsa, code):
    fake_plaid.holdings = client.PlaidError("ITEM_ERROR", code)
    run(item)
    assert status_of(item) == HoldingsStatus.UNAVAILABLE


@pytest.mark.parametrize("code", ["PRODUCT_NOT_READY", "NO_INVESTMENT_ACCOUNTS"])
def test_other_nothing_yet_codes_leave_the_status(fake_plaid, item, tfsa, code):
    fake_plaid.holdings = client.PlaidError("ITEM_ERROR", code)
    run(item)
    assert status_of(item) == HoldingsStatus.UNKNOWN


def test_an_item_without_the_investments_product_is_unavailable(fake_plaid, item, tfsa):
    fake_plaid.info = fake_plaid.info.__class__(
        **(vars(fake_plaid.info) | {"products": ["transactions"]})
    )
    run(item)
    assert status_of(item) == HoldingsStatus.UNAVAILABLE


def test_holdings_arriving_later_clear_unavailable(fake_plaid, item, tfsa):
    fake_plaid.holdings = client.PlaidError("ITEM_ERROR", "PRODUCTS_NOT_SUPPORTED")
    run(item)
    assert status_of(item) == HoldingsStatus.UNAVAILABLE
    fake_plaid.holdings = holdings()
    run(item)
    assert status_of(item) == HoldingsStatus.OK
