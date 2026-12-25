"""Runway: liquid savings, the trailing spending average and the projection with planned
income. Hand-worked numbers: today is 15 Oct 2026, liquid savings $6,500.00 and spending
averages $1,500.00 a month (July $1,000, August $1,500, September $2,000)."""

from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.banking import services as banking
from apps.core.audit import Actor
from apps.planning import runway
from apps.planning.models import IncomePeriod
from apps.transactions import services as transactions
from apps.transactions.models import Category

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 15)


def account(user, name, type, balance, **fields):
    return banking.create_account(
        Actor.for_user(user),
        user=user,
        name=name,
        type=type,
        opening_balance=Decimal(balance),
        balance_date=date(2026, 10, 10),
        **fields,
    )


def spend(user, where, amount, day):
    return transactions.create_transaction(
        Actor.for_user(user),
        account=where,
        merchant_name="Grocer",
        amount=Decimal(amount),
        date=day,
        category=Category.objects.get(user=user, name="Groceries"),
    )


@pytest.fixture
def saver(alice):
    """Chequing $5,000, savings $2,000 and a Visa owing $500 (liquid $6,500), a TFSA $3,000,
    an RRSP $10,000 (never counted), a line of credit and an archived savings account (both
    left out), and July to October spending."""
    chequing = account(alice, "Everyday", "chequing", "5000.00")
    account(alice, "Rainy day", "savings", "2000.00")
    account(alice, "Visa", "credit_card", "500.00")
    account(alice, "TFSA", "tfsa", "3000.00")
    account(alice, "RRSP", "rrsp", "10000.00")
    account(alice, "LOC", "line_of_credit", "1000.00")
    account(alice, "Old", "savings", "9999.00", archived=True)
    spend(alice, chequing, "-1000.00", date(2026, 7, 1))
    spend(alice, chequing, "-1500.00", date(2026, 8, 12))
    spend(alice, chequing, "-1800.00", date(2026, 9, 5))
    spend(alice, chequing, "-200.00", date(2026, 9, 28))
    spend(alice, chequing, "-300.00", date(2026, 10, 3))  # this month: not averaged
    return alice


def test_funds_count_cash_less_credit_cards(saver):
    funds = runway.funds(saver, TODAY)
    assert sorted(line.account.name for line in funds.cash) == ["Everyday", "Rainy day"]
    assert [line.account.name for line in funds.cards] == ["Visa"]
    assert [line.account.name for line in funds.investments] == ["TFSA"]
    assert (funds.cash_total, funds.cards_owed, funds.liquid) == (
        Decimal("7000.00"),
        Decimal("500.00"),
        Decimal("6500.00"),
    )
    assert funds.investments_total == Decimal("3000.00")


def test_spending_averages_full_months(saver):
    result = runway.spending(saver, TODAY, 3)
    assert [span.start for span in result.spans] == [
        date(2026, 7, 1),
        date(2026, 8, 1),
        date(2026, 9, 1),
    ]
    assert result.amounts == [Decimal("1000.00"), Decimal("1500.00"), Decimal("2000.00")]
    assert result.average == Decimal("1500.00")


def test_spending_leaves_out_months_before_the_transactions_start(saver):
    """Asked for 12 months, only July to September are covered."""
    assert len(runway.spending(saver, TODAY, 12).spans) == 3


def test_a_month_starting_after_its_first_week_is_left_out(alice):
    where = account(alice, "Everyday", "chequing", "100.00")
    spend(alice, where, "-50.00", date(2026, 8, 8))
    spend(alice, where, "-600.00", date(2026, 9, 20))
    spend(alice, where, "-10.00", date(2026, 10, 2))
    # $600 is 12x the one purchase before it, a one-off: counted back in here.
    result = runway.spending(alice, TODAY, 3, include_one_offs=True)
    assert [span.start for span in result.spans] == [date(2026, 9, 1)]
    assert result.average == Decimal("600.00")


def test_a_month_after_the_newest_transaction_is_left_out(alice):
    where = account(alice, "Everyday", "chequing", "100.00")
    spend(alice, where, "-400.00", date(2026, 7, 1))
    spend(alice, where, "-400.00", date(2026, 8, 30))
    result = runway.spending(alice, TODAY, 3)
    assert [span.start for span in result.spans] == [date(2026, 7, 1), date(2026, 8, 1)]
    assert result.newest == date(2026, 8, 30)


def test_no_income_runs_down_from_tomorrow(saver):
    """Oct 16-31 spends 16/31 of $1,500 ($774.19), leaving $5,725.81; Nov to Jan leave
    $1,225.81, which lasts 22 days into February (1,225.81 / 1,500 of 28 days)."""
    result = runway.runway(saver, TODAY)
    out = result.no_income
    assert result.segments[0].first == date(2026, 10, 16)
    assert result.segments[0].spending == Decimal("774.19")
    assert out.runs_out == date(2027, 2, 23)
    assert out.months == Decimal("4.3")  # 131 days


def test_planned_income_stretches_the_runway(saver):
    """$1,000 net a month from November: $500 a month down from $5,725.81 after October, so
    $225.81 is left after September 2027, and it lasts 14 days into October."""
    IncomePeriod.objects.create(
        user=saver, label="Part-time", amount="1000.00", start_date="2026-11-01"
    )
    result = runway.runway(saver, TODAY)
    out = result.with_income
    assert out.runs_out == date(2027, 10, 15)
    assert out.months == Decimal("12.0")
    assert not result.income_covers_spending
    assert [m.segment.span.start for m in result.table][:2] == [
        date(2026, 10, 1),
        date(2026, 11, 1),
    ]
    assert len(result.table) == 12
    assert result.table[1].segment.income == Decimal("1000.00")
    assert result.table[1].balance == Decimal("5225.81")
    # Counting the TFSA's $3,000 too: $8,725.81 after October lasts 17 months and 13 days.
    assert result.with_investments.runs_out == date(2028, 4, 14)
    assert result.with_investments.start == Decimal("9500.00")


def test_income_paid_earlier_this_month_is_not_counted_again(saver):
    """A paycheque on the 1st is already in today's balance."""
    IncomePeriod.objects.create(user=saver, label="Job", amount="1000.00", start_date="2026-01-01")
    IncomePeriod.objects.create(
        user=saver, label="Bonus", amount="50.00", frequency="once", start_date="2026-10-20"
    )
    result = runway.runway(saver, TODAY)
    assert result.segments[0].income == Decimal("50.00")
    assert result.segments[1].income == Decimal("1000.00")


def test_gross_income_counts_after_estimated_deductions(saver):
    IncomePeriod.objects.create(
        user=saver, label="Co-op", amount="5000.00", basis="gross", start_date="2026-11-01"
    )
    november = runway.runway(saver, TODAY).segments[1]
    assert Decimal("3000") < november.income < Decimal("5000")


def test_income_that_covers_spending_lasts(saver):
    IncomePeriod.objects.create(user=saver, label="Job", amount="2000.00", start_date="2026-10-16")
    result = runway.runway(saver, TODAY)
    assert result.with_income.lasts and result.with_income.runs_out is None
    assert result.income_covers_spending
    assert len(result.segments) == runway.HORIZON_MONTHS
    assert not result.no_income.lasts


def test_credit_cards_over_cash_is_no_runway(alice):
    where = account(alice, "Everyday", "chequing", "100.00")
    account(alice, "Visa", "credit_card", "900.00")
    spend(alice, where, "-300.00", date(2026, 9, 1))
    spend(alice, where, "-300.00", date(2026, 9, 30))
    result = runway.runway(alice, TODAY)
    assert result.with_income.months == Decimal("0.0")
    assert result.with_income.runs_out == TODAY
    assert result.with_investments is None


def test_not_ready_without_a_full_month_or_accounts(alice):
    assert not runway.runway(alice, TODAY).ready
    where = account(alice, "Everyday", "chequing", "100.00")
    spend(alice, where, "-30.00", date(2026, 10, 2))
    result = runway.runway(alice, TODAY)
    assert result.funds.has_accounts and not result.ready


def test_unknown_months_fall_back_to_three(saver):
    assert runway.runway(saver, TODAY, 5).spending.asked == 3


def test_page_shows_my_runway_only(client, saver, bob, monkeypatch):
    monkeypatch.setattr("apps.planning.views.timezone.localdate", lambda: TODAY)
    account(bob, "Bob's savings", "savings", "99999.00")
    IncomePeriod.objects.create(
        user=saver, label="Part-time", amount="1000.00", start_date="2026-11-01"
    )
    client.force_login(saver)
    page = client.get(reverse("runway")).content.decode()
    assert "12.0 months" in page and "until about Oct 15, 2027" in page
    assert "4.3 months" in page  # with no income
    assert "$6,500.00" in page and "$1,500.00 a month on average" in page
    assert "Rainy day <small>" in page and "Visa <small>owed" in page
    assert "99,999.00" not in page and "RRSP <small>" not in page and "LOC <small>" not in page
    assert 'aria-current="page">3 months' in page


def test_page_takes_other_averages_and_ignores_bad_ones(client, saver, monkeypatch):
    monkeypatch.setattr("apps.planning.views.timezone.localdate", lambda: TODAY)
    client.force_login(saver)
    page = client.get(reverse("runway") + "?months=12").content.decode()
    assert 'aria-current="page">12 months' in page
    assert "over the 3 full months your transactions cover" in page
    for bad in ("nope", "7"):
        page = client.get(reverse("runway") + f"?months={bad}").content.decode()
        assert 'aria-current="page">3 months' in page


@pytest.mark.parametrize(
    ("cash", "owed", "reason"),
    [
        ("100.00", "250.00", "Your credit card balances are more than your cash"),
        ("-50.00", None, "Your cash accounts add up to less than nothing"),
        ("-50.00", "-20.00", "Your cash accounts add up to less than nothing"),  # overpaid
        ("-50.00", "30.00", "Your cash accounts add up to less than nothing"),
        ("100.00", "100.00", "You have no cash left over"),
    ],
)
def test_page_gives_the_reason_nothing_is_left(client, alice, monkeypatch, cash, owed, reason):
    """It blamed credit cards whatever the reason, even with no card (ISSUE-707)."""
    monkeypatch.setattr("apps.planning.views.timezone.localdate", lambda: TODAY)
    everyday = account(alice, "Everyday", "chequing", cash)
    if owed is not None:
        account(alice, "Visa", "credit_card", owed)
    for month in (7, 8, 9):
        spend(alice, everyday, "-900.00", date(2026, month, 5))
    client.force_login(alice)
    page = client.get(reverse("runway")).content.decode()
    assert f"{reason}, so there's nothing to run down." in page
    assert page.count("nothing to run down") == 1


def test_page_empty_states(client, alice):
    client.force_login(alice)
    assert (
        "Add your chequing and savings accounts" in client.get(reverse("runway")).content.decode()
    )
    account(alice, "Everyday", "chequing", "100.00")
    assert "at least one full month" in client.get(reverse("runway")).content.decode()


def test_page_requires_login(client):
    response = client.get(reverse("runway"))
    assert response.status_code == 302 and "login" in response.url
