"""Derived holdings: the ledger replay (banking/derive.py), the rebuild on confirm and undo,
the account page, allocation and contribution room. Every file here is fake data."""

from datetime import date
from decimal import Decimal
from itertools import count
from pathlib import Path

import pytest
from django.urls import reverse

from apps.banking import derive, networth, services
from apps.banking.models import HoldingSnapshot, HoldingSource, InvestmentTransaction, Security
from apps.core.audit import Actor
from apps.imports import services as import_services
from apps.planning.contributions import Book
from apps.planning.models import ContributionRoom
from apps.transactions.models import Transaction

FIXTURE = Path(__file__).parents[2] / "imports" / "tests" / "fixtures" / "wealthsimple_activity.csv"
DAY = date(2026, 3, 2)
_ids = count()


@pytest.fixture
def tfsa(alice):
    return services.create_account(Actor.for_user(alice), name="TFSA", type="tfsa")


@pytest.fixture
def plaid_tfsa(tfsa):
    from apps.plaid_sync.models import HoldingsStatus
    from apps.plaid_sync.tests.conftest import make_credentials, make_item

    item = make_item(make_credentials(tfsa.user))
    item.holdings_status = HoldingsStatus.OK
    item.save()
    tfsa.plaid_item = item
    tfsa.plaid_account_id = "acc-tfsa"
    tfsa.source = "plaid"
    tfsa.save()
    return tfsa


def security(user, ticker, name=""):
    return services.manual_security(
        Actor.for_user(user), user, name=name or ticker, ticker=ticker, type="equity"
    )


def row(account, day, type, held=None, quantity="0", price=None, amount="0", **fields):
    """An imported ledger row (an `import:` key, as activity.confirm saves)."""
    return InvestmentTransaction.objects.create(
        user=account.user,
        account=account,
        plaid_investment_transaction_id=f"{InvestmentTransaction.IMPORT_PREFIX}{next(_ids)}",
        date=day,
        type=type,
        security=held,
        quantity=Decimal(quantity),
        price=Decimal(price) if price is not None else None,
        amount=Decimal(amount),
        currency=fields.pop("currency", "CAD"),
        **fields,
    )


def replayed(account):
    return derive.replay(derive.ledger(account))


def messages(result):
    return [message for _security, message in result.issues]


# The replay


def test_average_cost_and_sells_at_average_cost(alice, tfsa):
    xeqt = security(alice, "XEQT")
    row(tfsa, date(2026, 1, 5), "buy", xeqt, "10", "30", "-300.00")
    row(tfsa, date(2026, 2, 5), "buy", xeqt, "10", "36", "-360.00")
    row(tfsa, DAY, "sell", xeqt, "-5", "40", "200.00")
    result = replayed(tfsa)
    position = result.positions[xeqt.pk]
    assert position.quantity == Decimal("15")
    # 660 for 20 shares, average 33; five sold at average cost leave 495.
    assert position.cost == Decimal("495")
    assert position.price == Decimal("40")
    assert position.value == Decimal("600.00")
    assert result.date == DAY
    assert result.cash == {"CAD": Decimal("-460.00")}
    assert result.issues == [(None, messages(result)[0])]  # only the negative cash


def test_a_buy_with_commission_costs_the_cash_paid(alice, tfsa):
    xeqt = security(alice, "XEQT")
    row(tfsa, DAY, "buy", xeqt, "10", "30", "-309.99", fees=Decimal("9.99"))
    assert replayed(tfsa).positions[xeqt.pk].cost == Decimal("309.99")


def test_selling_everything_resets_the_cost(alice, tfsa):
    xeqt = security(alice, "XEQT")
    row(tfsa, date(2026, 1, 5), "buy", xeqt, "10", "30", "-300.00")
    row(tfsa, date(2026, 1, 6), "sell", xeqt, "-10", "31", "310.00")
    row(tfsa, DAY, "buy", xeqt, "2", "40", "-80.00")
    position = replayed(tfsa).positions[xeqt.pk]
    assert (position.quantity, position.cost) == (Decimal("2"), Decimal("80.00"))


def test_split_keeps_total_cost_and_scales_the_last_price(alice, tfsa):
    xeqt = security(alice, "XEQT")
    row(tfsa, date(2026, 1, 5), "buy", xeqt, "10", "30", "-300.00")
    row(tfsa, DAY, "transfer", xeqt, "10", subtype="split")  # 2 for 1
    position = replayed(tfsa).positions[xeqt.pk]
    assert (position.quantity, position.cost) == (Decimal("20"), Decimal("300.00"))
    assert position.price == Decimal("15")
    assert position.value == Decimal("300.00")


def test_signed_transfers(alice, tfsa):
    xeqt = security(alice, "XEQT")
    row(tfsa, date(2026, 1, 5), "buy", xeqt, "10", "30", "-300.00")
    row(tfsa, date(2026, 2, 1), "transfer", xeqt, "-4")  # out, at average cost
    position = replayed(tfsa).positions[xeqt.pk]
    assert (position.quantity, position.cost) == (Decimal("6"), Decimal("180"))
    row(tfsa, DAY, "transfer", xeqt, "4")  # back in, cost unknown
    result = replayed(tfsa)
    position = result.positions[xeqt.pk]
    assert (position.quantity, position.cost) == (Decimal("10"), Decimal("180"))
    assert [issue for issue in result.issues if issue[0]] == [
        ("XEQT", f"Transfer in on {DAY} has no cost, so the book cost is too low.")
    ]


def test_same_day_buy_before_sell(alice, tfsa):
    xeqt = security(alice, "XEQT")
    row(tfsa, DAY, "sell", xeqt, "-5", "31", "155.00")
    row(tfsa, DAY, "buy", xeqt, "10", "30", "-300.00")
    result = replayed(tfsa)
    assert result.positions[xeqt.pk].quantity == Decimal("5")
    assert not [s for s, _ in result.issues if s]


def test_incomplete_history_is_reported_not_hidden(alice, tfsa):
    xeqt, vfv, gone = security(alice, "XEQT"), security(alice, "VFV"), security(alice, "ZAG")
    row(tfsa, date(2026, 1, 1), "cash", amount="1000.00", subtype="deposit")
    row(tfsa, date(2026, 1, 5), "buy", xeqt, "5", "30", "-150.00")
    row(tfsa, date(2026, 2, 5), "sell", xeqt, "-8", "31", "248.00")  # more than held
    row(tfsa, date(2026, 2, 6), "transfer", vfv, "3")  # in with no cost, no trade price
    row(tfsa, DAY, "sell", gone, "-2", "15", "30.00")  # never bought
    result = replayed(tfsa)
    assert result.positions[xeqt.pk].quantity == Decimal("-3")
    labels = {label for label, _message in result.issues}
    assert labels == {"XEQT", "VFV", "ZAG"}
    assert any("No trade price" in message for message in messages(result))
    assert any("below zero, so it's left out" in message for message in messages(result))
    # Below-zero positions are left out; VFV is valued at its (zero) book cost.
    held = {each["security"].ticker: each for each in result.holdings()}
    assert set(held) == {"VFV"}
    assert held["VFV"]["value"] == Decimal("0.00") and held["VFV"]["price"] is None


def test_cash_per_currency(alice, tfsa):
    aapl = security(alice, "AAPL")
    row(tfsa, date(2026, 1, 1), "cash", amount="1000.00", subtype="deposit")
    row(tfsa, date(2026, 1, 2), "cash", amount="400.00", subtype="deposit", currency="USD")
    row(tfsa, date(2026, 1, 3), "buy", aapl, "1", "200", "-200.00", currency="USD")
    row(tfsa, date(2026, 1, 4), "cash", aapl, amount="0.50", subtype="dividend", currency="USD")
    row(tfsa, DAY, "fee", aapl, amount="-0.08", subtype="tax", currency="USD")
    result = replayed(tfsa)
    assert result.cash == {"CAD": Decimal("1000.00"), "USD": Decimal("200.42")}
    assert result.positions[aapl.pk].currency == "USD"
    assert result.issues == []


def test_plaid_rows_are_left_out(alice, tfsa):
    xeqt = security(alice, "XEQT")
    row(tfsa, DAY, "buy", xeqt, "10", "30", "-300.00")
    InvestmentTransaction.objects.create(
        user=alice,
        account=tfsa,
        plaid_investment_transaction_id="plaid-1",
        date=DAY,
        type="buy",
        security=xeqt,
        quantity=Decimal("10"),
        amount=Decimal("-300.00"),
        currency="CAD",
    )
    assert replayed(tfsa).positions[xeqt.pk].quantity == Decimal("10")


# Spinoffs


def trp_history(account):
    trp, sobo = security(account.user, "TRP"), security(account.user, "SOBO")
    row(account, date(2024, 1, 5), "buy", trp, "100", "50", "-5000.00")
    row(account, date(2024, 10, 2), "transfer", sobo, "20", subtype="split")
    return trp, sobo


def test_trp_spinoff_moves_nine_percent_of_cost(alice, tfsa):
    trp, sobo = trp_history(tfsa)
    result = replayed(tfsa)
    assert result.positions[trp.pk].cost == Decimal("4550.00")
    assert result.positions[trp.pk].quantity == Decimal("100")
    assert result.positions[sobo.pk].cost == Decimal("450.00")
    assert result.positions[sobo.pk].quantity == Decimal("20")
    # SOBO has no trade price yet: valued at book cost and reported, but no "no cost" issue.
    assert messages(result) == [
        "No trade price, so it's valued at its book cost.",
        "Cash in CAD is below zero (-5000.00 CAD): deposits or older activity may be missing.",
    ]


def test_trp_spinoff_sells_after_use_the_lower_cost(alice, tfsa):
    trp, _sobo = trp_history(tfsa)
    row(tfsa, date(2024, 11, 1), "sell", trp, "-50", "60", "3000.00")
    assert replayed(tfsa).positions[trp.pk].cost == Decimal("2275.00")


def test_spinoff_receipt_that_doesnt_match_moves_no_cost(alice, tfsa):
    trp, sobo = security(alice, "TRP"), security(alice, "SOBO")
    row(tfsa, date(2024, 1, 5), "buy", trp, "100", "50", "-5000.00")
    row(tfsa, date(2024, 10, 2), "transfer", sobo, "50", subtype="split")
    result = replayed(tfsa)
    assert result.positions[trp.pk].cost == Decimal("5000.00")
    assert result.positions[sobo.pk].cost == Decimal("0")
    assert any("spinoff shares don't match" in message for message in messages(result))


# Rebuild


def test_rebuild_writes_one_derived_snapshot_with_cash(alice, tfsa):
    xeqt = security(alice, "XEQT")
    row(tfsa, date(2026, 1, 1), "cash", amount="1000.00", subtype="deposit")
    row(tfsa, DAY, "buy", xeqt, "10", "30", "-300.00")
    derive.rebuild(Actor.for_user(alice), tfsa)
    rows = {r.security.ticker or r.security.name: r for r in HoldingSnapshot.objects.all()}
    assert set(rows) == {"XEQT", "Cash (CAD)"}
    assert {r.date for r in rows.values()} == {DAY}
    assert {r.source for r in rows.values()} == {HoldingSource.DERIVED}
    assert (rows["XEQT"].value, rows["XEQT"].book_cost) == (Decimal("300.00"), Decimal("300.00"))
    cash = rows["Cash (CAD)"]
    assert cash.value == Decimal("700.00") and cash.security.is_cash_equivalent
    # Rebuilding again changes nothing and reuses the cash security.
    derive.rebuild(Actor.for_user(alice), tfsa)
    assert HoldingSnapshot.objects.count() == 2
    assert Security.objects.filter(type="cash").count() == 1


def test_rebuild_moves_the_snapshot_and_keeps_manual_days(alice, tfsa):
    actor = Actor.for_user(alice)
    xeqt = security(alice, "XEQT")
    row(tfsa, date(2026, 1, 5), "buy", xeqt, "10", "30", "-300.00")
    derive.rebuild(actor, tfsa)
    services.replace_manual_holdings(
        actor,
        tfsa,
        date(2026, 2, 1),
        [
            {
                "name": "XEQT",
                "ticker": "XEQT",
                "type": "etf",
                "quantity": Decimal("10"),
                "price": Decimal("32"),
                "value": Decimal("320.00"),
                "currency": "CAD",
            }
        ],
    )
    row(tfsa, DAY, "buy", xeqt, "1", "33", "-33.00")
    derive.rebuild(actor, tfsa)
    days = dict(HoldingSnapshot.objects.values_list("date", "source"))
    assert days == {date(2026, 2, 1): HoldingSource.MANUAL, DAY: HoldingSource.DERIVED}


def test_rebuild_with_an_empty_ledger_removes_derived_snapshots(alice, tfsa):
    xeqt = security(alice, "XEQT")
    bought = row(tfsa, DAY, "buy", xeqt, "10", "30", "-300.00")
    derive.rebuild(Actor.for_user(alice), tfsa)
    bought.delete()
    derive.rebuild(Actor.for_user(alice), tfsa)
    assert not HoldingSnapshot.objects.exists()


def test_rebuild_is_off_when_plaid_provides_holdings(alice, plaid_tfsa):
    row(plaid_tfsa, DAY, "buy", security(alice, "XEQT"), "10", "30", "-300.00")
    assert derive.rebuild(Actor.for_user(alice), plaid_tfsa) is None
    assert not HoldingSnapshot.objects.exists()


# Confirm and undo of an activity file


def import_fixture(account):
    actor = Actor.for_user(account.user)
    batch = import_services.create_batch(actor, account, FIXTURE.read_bytes())
    (confirmed,) = import_services.confirm_group(actor, batch.group)
    return confirmed


def test_confirm_derives_the_fixture_holdings(alice, tfsa):
    import_fixture(tfsa)
    rows = {
        r.security.ticker or r.security.name: r
        for r in HoldingSnapshot.objects.filter(account=tfsa).select_related("security")
    }
    assert {r.date for r in rows.values()} == {date(2026, 10, 14)}
    # XEQT: 10 bought for 305, 2 sold at average cost, then a 2-for-1 split: 16 shares,
    # cost 244, the last trade price 31.00 halved by the split.
    xeqt = rows["XEQT"]
    assert (xeqt.quantity, xeqt.price, xeqt.value, xeqt.book_cost) == (
        Decimal("16"),
        Decimal("15.5"),
        Decimal("248.00"),
        Decimal("244.00"),
    )
    assert (rows["CASH"].value, rows["CASH"].book_cost) == (Decimal("200.05"), Decimal("200.05"))
    assert (rows["AAPL"].value, rows["AAPL"].currency) == (Decimal("300.00"), "USD")
    assert rows["Cash (CAD)"].value == Decimal("666.44")
    assert rows["Cash (USD)"].value == Decimal("-300.15")


def test_undo_rebuilds_the_derived_holdings(alice, tfsa):
    actor = Actor.for_user(alice)
    first = import_fixture(tfsa)
    later = (
        b"effective_date,activity_type,activity_sub_type,symbol,name,currency,quantity,"
        b"unit_price,commission,net_cash_amount\n"
        b"2026-11-02,Trade,BUY,XEQT.TO,iShares Core Equity ETF Portfolio,CAD,4,16.00,0,-64.00\n"
    )
    batch = import_services.create_batch(actor, tfsa, later)
    (second,) = import_services.confirm_group(actor, batch.group)
    snapshot = HoldingSnapshot.objects.filter(account=tfsa)
    assert set(snapshot.values_list("date", flat=True)) == {date(2026, 11, 2)}
    assert snapshot.get(security__ticker="XEQT").quantity == Decimal("20")
    import_services.undo_batch(actor, second)
    assert set(snapshot.values_list("date", flat=True)) == {date(2026, 10, 14)}
    assert snapshot.get(security__ticker="XEQT").quantity == Decimal("16")
    import_services.undo_batch(actor, first)
    assert not snapshot.exists()


# Allocation and contribution room


def test_allocation_uses_the_derived_snapshot(alice, tfsa, usd_rates):
    usd_rates({date(2026, 10, 14): "1.40"})
    import_fixture(tfsa)
    parts = {part.name: part.amount for part in networth.allocation(alice, date(2026, 11, 1)).parts}
    assert parts["ETF"] == Decimal("448.05")  # XEQT 248.00 + CASH (the Global X ETF) 200.05
    assert parts["Equity"] == Decimal("420.00")  # AAPL, 300 USD at 1.40
    assert parts["Cash"] == Decimal("246.23")  # 666.44 CAD less 300.15 USD at 1.40
    # Before the last activity there's no snapshot: the account counts by its balance.
    assert networth.allocation(alice, date(2026, 10, 13)).parts == []


def test_imported_activity_takes_over_contribution_room_without_double_counting(alice, tfsa):
    ContributionRoom.objects.create(user=alice, kind="tfsa", year=2026, room=Decimal("7000.00"))
    for day, amount in [(date(2026, 1, 5), "100.00"), (date(2026, 9, 2), "1000.00")]:
        # The same deposits from a cash CSV imported earlier, as budget transactions.
        Transaction.objects.create(
            user=alice,
            account=tfsa,
            date=day,
            amount=Decimal(amount),
            currency="CAD",
            merchant_name="Deposit",
            kind="income",
        )
    import_fixture(tfsa)
    current = Book(alice, date(2026, 11, 19))["tfsa"].current
    # January's deposit (before the ledger's first row) counts from the transactions; the
    # September one only once, from the ledger; the October withdrawal from the ledger.
    assert (current.contributed, current.withdrawn) == (Decimal("1100.00"), Decimal("150.00"))


# The account page


def test_account_page_shows_derived_holdings_book_cost_and_issues(
    client, alice, tfsa, usd_rates, valet_down
):
    usd_rates({date(2026, 10, 14): "1.40"})
    import_fixture(tfsa)
    client.force_login(alice)
    response = client.get(reverse("account_detail", args=[tfsa.pk]))
    page = response.content.decode()
    assert "derived from imported activity" in page
    assert "Book cost" in page and "244.00 CAD" in page
    assert response.context["holdings_source"] == HoldingSource.DERIVED
    assert "The imported history looks incomplete" in page
    assert "Cash in USD is below zero" in page


def test_account_page_without_issues_or_derived_rows(client, alice, tfsa):
    xeqt = security(alice, "XEQT")
    row(tfsa, date(2026, 1, 1), "cash", amount="1000.00", subtype="deposit")
    row(tfsa, DAY, "buy", xeqt, "10", "30", "-300.00")
    derive.rebuild(Actor.for_user(alice), tfsa)
    client.force_login(alice)
    page = client.get(reverse("account_detail", args=[tfsa.pk])).content.decode()
    assert "derived from imported activity" in page
    assert "looks incomplete" not in page


def test_another_users_account_page_is_not_found(client, bob, alice, tfsa):
    import_fixture(tfsa)
    client.force_login(bob)
    assert client.get(reverse("account_detail", args=[tfsa.pk])).status_code == 404
