"""Investment returns (banking/returns.py): value vs money put in, income and costs, XIRR, where
returns start, FX, the account page and the Returns tab. Every figure here is fake data."""

from datetime import date, timedelta
from decimal import Decimal
from itertools import count

from django.urls import reverse

from apps.banking import returns, services
from apps.banking.models import (
    Account,
    BalanceSnapshot,
    HoldingSnapshot,
    HoldingSource,
    InvestmentTransaction,
)
from apps.core.audit import Actor
from apps.transactions.models import Transaction

_ids = count()


def account(user, type="tfsa", currency="CAD", name=None):
    return Account.objects.create(
        user=user, name=name or f"My {type}", type=type, currency=currency
    )


def balance(where, day, amount, currency=None):
    return BalanceSnapshot.objects.create(
        user=where.user,
        account=where,
        date=day,
        balance=Decimal(amount),
        currency=currency or where.currency,
    )


def row(where, day, type, amount="0", subtype="", currency="CAD", **fields):
    return InvestmentTransaction.objects.create(
        user=where.user,
        account=where,
        plaid_investment_transaction_id=f"id-{next(_ids)}",
        date=day,
        type=type,
        subtype=subtype,
        amount=Decimal(amount),
        currency=currency,
        **fields,
    )


def deposit(where, day, amount, **fields):
    return row(where, day, "cash", amount, "deposit", **fields)


def holding(where, day, value, currency="CAD", book_cost=None, ticker="VFV"):
    security = services.manual_security(
        Actor.for_user(where.user), where.user, name=ticker, ticker=ticker, type="equity"
    )
    return HoldingSnapshot.objects.create(
        user=where.user,
        account=where,
        date=day,
        security=security,
        quantity=Decimal(10),
        value=Decimal(value),
        currency=currency,
        book_cost=None if book_cost is None else Decimal(book_cost),
        source=HoldingSource.MANUAL,
    )


# XIRR


def test_xirr_of_ten_percent_over_a_year():
    rate = returns.xirr([(date(2025, 1, 1), Decimal(-1000)), (date(2026, 1, 1), Decimal(1100))])
    assert abs(rate - Decimal("0.1")) < Decimal("0.00001")


def test_xirr_weights_money_by_how_long_it_was_in():
    # 1,000 for a year and 1,000 for half a year, ending at 2,150.
    rate = returns.xirr(
        [
            (date(2025, 1, 1), Decimal(-1000)),
            (date(2025, 7, 2), Decimal(-1000)),
            (date(2026, 1, 1), Decimal(2150)),
        ]
    )
    assert Decimal("0.09") < rate < Decimal("0.11")


def test_xirr_of_a_loss():
    rate = returns.xirr([(date(2025, 1, 1), Decimal(-1000)), (date(2026, 1, 1), Decimal(800))])
    assert abs(rate - Decimal("-0.2")) < Decimal("0.00001")


def test_xirr_needs_money_both_ways():
    assert returns.xirr([(date(2025, 1, 1), Decimal(-1000))]) is None
    assert returns.xirr([(date(2025, 1, 1), Decimal(-1000)), (date(2026, 1, 1), 0)]) is None


def test_a_zero_percent_has_no_minus_sign():
    assert str(returns._percent(Decimal("-0.0000001"))) == "0.0"


def test_xirr_adds_up_same_day_flows():
    rate = returns.xirr(
        [
            (date(2025, 1, 1), Decimal(-600)),
            (date(2025, 1, 1), Decimal(-400)),
            (date(2026, 1, 1), Decimal(1100)),
        ]
    )
    assert abs(rate - Decimal("0.1")) < Decimal("0.00001")


# One account


def test_from_the_first_activity_with_deposits_income_and_fees(alice):
    tfsa = account(alice)
    deposit(tfsa, date(2025, 1, 1), "1000")
    deposit(tfsa, date(2025, 6, 1), "500", is_contribution=True)
    row(tfsa, date(2025, 3, 1), "buy", "-900")
    row(tfsa, date(2025, 4, 1), "cash", "12.50", "dividend")
    row(tfsa, date(2025, 5, 1), "cash", "1.25", "interest")
    row(tfsa, date(2025, 5, 2), "fee", "-4.99", "account fee")
    row(tfsa, date(2025, 8, 1), "cash", "-200", "withdrawal")
    holding(tfsa, date(2026, 3, 1), "1500")

    r = returns.account_return(tfsa)

    assert not r.missing
    assert r.from_activity
    assert (r.start, r.end) == (date(2025, 1, 1), date(2026, 3, 1))
    assert (r.opening, r.deposits, r.withdrawals) == (0, Decimal(1500), Decimal(200))
    assert r.net_invested == Decimal(1300)
    assert r.value == Decimal(1500)
    assert r.gain == Decimal(200)
    assert r.gain_percent == Decimal("15.4")
    assert (r.income, r.costs) == (Decimal("13.75"), Decimal("4.99"))
    assert r.annual is not None and r.annual > 0
    assert any("assuming the account was empty" in note for note in r.notes)


def test_from_the_first_balance_with_an_opening_value(alice):
    tfsa = account(alice)
    deposit(tfsa, date(2024, 6, 1), "5000")  # before the first balance: inside it
    balance(tfsa, date(2025, 1, 1), "10000")
    deposit(tfsa, date(2025, 1, 1), "999")  # the opening day: inside it too
    deposit(tfsa, date(2025, 7, 1), "1000")
    balance(tfsa, date(2026, 1, 1), "12100")

    r = returns.account_return(tfsa)

    assert not r.from_activity
    assert (r.start, r.end, r.opening) == (date(2025, 1, 1), date(2026, 1, 1), Decimal(10000))
    assert r.deposits == Decimal(1000)
    assert r.gain == Decimal(1100)
    assert r.gain_percent == Decimal("10.0")
    assert Decimal("10") < r.annual < Decimal("11")
    assert any("first balance on record (Jan 1, 2025)" in note for note in r.notes)


def test_activity_after_the_newest_value_waits(alice):
    tfsa = account(alice)
    balance(tfsa, date(2025, 1, 1), "1000")
    balance(tfsa, date(2025, 6, 1), "1100")
    deposit(tfsa, date(2025, 7, 1), "500")
    r = returns.account_return(tfsa)
    assert r.deposits == 0 and r.gain == Decimal(100)


def test_under_a_year_has_no_annual_return(alice):
    tfsa = account(alice)
    balance(tfsa, date(2025, 1, 1), "1000")
    balance(tfsa, date(2025, 12, 1), "1100")
    r = returns.account_return(tfsa)
    assert r.gain == Decimal(100)
    assert r.annual is None and r.short_history


def test_a_later_balance_beats_older_holdings_and_a_same_day_balance_wins(alice):
    tfsa = account(alice)
    deposit(tfsa, date(2025, 1, 1), "1000")
    holding(tfsa, date(2025, 6, 1), "900")
    balance(tfsa, date(2025, 6, 1), "1050")  # includes cash the holdings leave out
    r = returns.account_return(tfsa)
    assert r.value == Decimal(1050) and r.value_is_balance
    holding(tfsa, date(2025, 9, 1), "1200", ticker="XEQT")
    r = returns.account_return(tfsa)
    assert (r.end, r.value, r.value_is_balance) == (date(2025, 9, 1), Decimal(1200), False)


def test_usd_values_and_flows_convert_at_their_dates(alice, usd_rates, valet_down):
    usd_rates({date(2025, 1, 1): "1.40", date(2026, 1, 1): "1.30"})
    rrsp = account(alice, "rrsp", currency="USD")
    deposit(rrsp, date(2025, 1, 1), "1000", currency="USD")
    balance(rrsp, date(2026, 1, 1), "1100")
    r = returns.account_return(rrsp)
    assert r.deposits == Decimal("1400.00")
    assert r.value == Decimal("1430.00")
    assert r.gain == Decimal("30.00")


def test_cash_and_share_transfers_count_as_money_moved(alice):
    taxable = account(alice, "non_registered")
    vfv = services.manual_security(
        Actor.for_user(alice), alice, name="VFV", ticker="VFV", type="equity"
    )
    row(taxable, date(2025, 1, 1), "transfer", "2000", "transfer")
    row(
        taxable,
        date(2025, 2, 1),
        "transfer",
        subtype="transfer",
        security=vfv,
        quantity=Decimal(10),
        price=Decimal("100"),
    )
    row(taxable, date(2025, 3, 1), "transfer", "-500", "transfer")
    # A split moves nothing.
    row(taxable, date(2025, 4, 1), "transfer", subtype="split", security=vfv, quantity=10)
    balance(taxable, date(2026, 1, 1), "3000")
    r = returns.account_return(taxable)
    assert (r.deposits, r.withdrawals) == (Decimal(3000), Decimal(500))
    assert r.gain == Decimal(500)
    assert not [note for note in r.notes if "no price" in note]


def test_shares_moved_without_a_price_are_noted(alice):
    taxable = account(alice, "non_registered")
    vfv = services.manual_security(
        Actor.for_user(alice), alice, name="VFV", ticker="VFV", type="equity"
    )
    row(taxable, date(2025, 1, 1), "transfer", subtype="transfer", security=vfv, quantity=5)
    balance(taxable, date(2026, 1, 1), "600")
    r = returns.account_return(taxable)
    assert r.deposits == 0
    assert any("Shares moved in on Jan 1, 2025 have no price" in note for note in r.notes)


def test_a_registered_account_without_a_ledger_uses_its_transactions(alice):
    tfsa = account(alice)
    for day, amount in ((date(2025, 1, 1), "1000"), (date(2025, 3, 1), "-100")):
        Transaction.objects.create(
            user=alice,
            account=tfsa,
            date=day,
            amount=Decimal(amount),
            currency="CAD",
            merchant_name="Deposit",
            kind="income" if Decimal(amount) > 0 else "expense",
        )
    balance(tfsa, date(2026, 2, 1), "1000")
    r = returns.account_return(tfsa)
    assert (r.deposits, r.withdrawals) == (Decimal(1000), Decimal(100))
    assert r.gain == Decimal(100)
    assert r.from_activity


def test_transactions_before_the_ledger_count_once(alice):
    tfsa = account(alice)
    Transaction.objects.create(
        user=alice,
        account=tfsa,
        date=date(2025, 1, 1),
        amount=Decimal(1000),
        currency="CAD",
        merchant_name="Deposit",
        kind="income",
    )
    # The same deposit after the ledger starts, as a transaction and a ledger row.
    deposit(tfsa, date(2025, 2, 1), "500")
    Transaction.objects.create(
        user=alice,
        account=tfsa,
        date=date(2025, 2, 1),
        amount=Decimal(500),
        currency="CAD",
        merchant_name="Deposit",
        kind="income",
    )
    balance(tfsa, date(2026, 2, 1), "1600")
    assert returns.account_return(tfsa).deposits == Decimal(1500)


def test_what_has_no_return(alice):
    assert returns.account_return(account(alice)).missing == "No balance or holdings yet."
    taxable = account(alice, "non_registered")
    balance(taxable, date(2025, 1, 1), "100")
    balance(taxable, date(2026, 1, 1), "200")
    assert "No deposits or withdrawals" in returns.account_return(taxable).missing
    tfsa = account(alice)
    balance(tfsa, date(2025, 1, 1), "100")
    assert "second balance" in returns.account_return(tfsa).missing


# The total


def test_the_total_pools_accounts(alice, bob):
    tfsa = account(alice)
    balance(tfsa, date(2025, 1, 1), "1000")
    balance(tfsa, date(2026, 1, 1), "1100")
    rrsp = account(alice, "rrsp")
    balance(rrsp, date(2025, 1, 1), "1000")
    balance(rrsp, date(2026, 1, 1), "1100")
    account(alice, "fhsa")  # nothing yet: listed, not counted
    account(alice, "chequing")  # not an investment account
    archived = account(alice, "rrsp", name="Old RRSP")
    archived.archived = True
    archived.save()
    other = account(bob)
    balance(other, date(2025, 1, 1), "1")
    balance(other, date(2026, 1, 1), "50")

    total = returns.for_user(alice)

    assert [r.account for r in total.accounts] == sorted(
        [tfsa, rrsp, Account.objects.get(user=alice, type="fhsa")], key=lambda a: a.name
    )
    assert len(total.included) == 2
    assert (total.value, total.net_invested, total.gain) == (
        Decimal(2200),
        Decimal(2000),
        Decimal(200),
    )
    assert total.gain_percent == Decimal("10.0")
    assert abs(total.annual - Decimal("10.0")) <= Decimal("0.1")


def test_an_empty_total():
    total = returns.Total([])
    assert total.value is None and total.annual is None and total.gain_percent is None


# Pages


def test_the_account_page_shows_returns_and_holding_gains(client, alice):
    tfsa = account(alice)
    deposit(tfsa, date(2025, 1, 1), "1000")
    holding(tfsa, date(2026, 3, 1), "1250", book_cost="1000")
    client.force_login(alice)
    page = client.get(reverse("account_detail", args=[tfsa.pk])).content.decode()
    assert 'id="returns"' in page
    assert "$250.00" in page and "(25.0%)" in page
    assert '<th class="num">Gain</th>' in page and "$250.00 CAD" in page
    assert reverse("investment_returns") in page


def test_a_holding_loss_shows_as_negative(client, alice):
    tfsa = account(alice)
    holding(tfsa, date(2026, 3, 1), "900", book_cost="1000")
    client.force_login(alice)
    page = client.get(reverse("account_detail", args=[tfsa.pk])).content.decode()
    assert "−$100.00 CAD" in page


def test_a_cash_account_page_has_no_returns(client, alice):
    chequing = account(alice, "chequing")
    client.force_login(alice)
    page = client.get(reverse("account_detail", args=[chequing.pk])).content.decode()
    assert 'id="returns"' not in page


def test_the_returns_tab_lists_only_your_accounts(client, alice, bob):
    tfsa = account(alice, name="Alice TFSA")
    balance(tfsa, date.today() - timedelta(days=400), "1000")
    balance(tfsa, date.today(), "1100")
    account(alice, "fhsa", name="Alice FHSA")
    secret = account(bob, name="Bob TFSA")
    balance(secret, date(2025, 1, 1), "5")
    client.force_login(alice)
    response = client.get(reverse("investment_returns"))
    assert response.status_code == 200
    page = response.content.decode()
    assert "Alice TFSA" in page and "Alice FHSA" in page and "Bob TFSA" not in page
    assert "$100.00" in page and "(10.0%)" in page
    assert "No balance or holdings yet." in page
    assert f'<a href="{reverse("investment_returns")}" aria-current="page">Returns</a>' in page


def test_the_returns_tab_without_accounts(client, alice):
    client.force_login(alice)
    page = client.get(reverse("investment_returns")).content.decode()
    assert "No investment accounts yet." in page


def test_the_returns_tab_needs_a_sign_in(client):
    response = client.get(reverse("investment_returns"))
    assert response.status_code == 302
