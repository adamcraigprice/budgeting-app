"""Home's lead sentence, what's coming up and the questions it offers (today.py)."""

from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.budgets import rollover, summary
from apps.budgets.models import Budget
from apps.insights import charts, today
from apps.planning import recurring
from apps.planning.models import IncomePeriod, RecurringExpense
from apps.transactions.models import Category

TODAY = date(2026, 10, 28)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args, **kwargs: TODAY)


def budget(user, amount, name="Dining"):
    return Budget.objects.create(
        user=user,
        category=Category.objects.get(user=user, name=name),
        period="monthly",
        amount=amount,
        start_date=date(2026, 1, 1),
    )


def pay(user, day=date(2026, 10, 30), amount="1450.00", **fields):
    values = {"label": "Pay", "frequency": "biweekly", "start_date": day} | fields
    return IncomePeriod.objects.create(user=user, amount=amount, **values)


def bill(user, label, day, amount, **fields):
    values = {"frequency": "monthly", "start_date": day} | fields
    return RecurringExpense.objects.create(user=user, label=label, amount=amount, **values)


def coming(user):
    return today.coming_up(user, TODAY, recurring.audit(user, TODAY))


def lead(user):
    budgets = summary.overview(user, charts.month_containing(TODAY))
    return today.brief(TODAY, rollover.today_for(user, TODAY), budgets, coming(user))


def questions(user):
    return today.questions(summary.overview(user, charts.month_containing(TODAY)), coming(user))


# --- Coming up ----------------------------------------------------------------------------------


def test_lists_the_next_two_weeks_soonest_first(alice):
    pay(alice)
    bill(alice, "Rent", date(2026, 11, 1), "780.00")
    bill(alice, "Too far", date(2026, 11, 12), "5.00")
    bill(alice, "Phone", TODAY, "45.00")
    found = [(e.date.day, e.label, e.direction) for e in coming(alice).events]
    assert found == [(28, "Phone", "out"), (30, "Pay", "in"), (1, "Rent", "out")]


def test_due_counts_only_the_bills_before_the_next_pay(alice):
    pay(alice)
    bill(alice, "Rent", date(2026, 11, 1), "780.00")
    bill(alice, "Phone", date(2026, 10, 29), "45.00")
    assert coming(alice).due == Decimal("45.00")


def test_a_bill_charged_a_few_days_early_is_done(alice, category, txn):
    phone = bill(alice, "Phone", date(2026, 7, 29), "45.00", merchant="Rogers")
    txn("-45.00", category("Phone & internet"), date(2026, 10, 27), merchant="Rogers")
    assert phone.payment_dates(TODAY, date(2026, 11, 1)) == [date(2026, 10, 29)]
    assert coming(alice).events == []


def test_something_else_from_the_same_company_isnt_the_bill(alice, category, txn):
    bill(alice, "Phone", date(2026, 7, 29), "45.00", merchant="Rogers")
    txn("-5.00", category("Phone & internet"), date(2026, 10, 27), merchant="Rogers")
    assert [e.label for e in coming(alice).events] == ["Phone"]
    # The bill, then something small: the bill is still paid.
    txn("-46.50", category("Phone & internet"), date(2026, 10, 26), merchant="Rogers")
    assert coming(alice).events == []


def test_a_charge_that_looks_regular_is_marked_likely(alice, category, txn):
    for month in (8, 9, 10):
        txn("-18.99", category("Subscriptions"), date(2026, month, 3), merchant="Netflix")
    (event,) = coming(alice).events
    assert (event.label, event.date, event.likely) == ("Netflix", date(2026, 11, 3), True)


def test_gross_pay_shows_as_take_home(alice):
    pay(alice, amount="3000.00", basis="gross")
    assert Decimal("1500") < coming(alice).next_pay.amount < Decimal("3000")


def test_never_anothers(alice, bob):
    pay(bob)
    bill(bob, "Rent", date(2026, 10, 30), "1.00")
    assert coming(alice).events == []


# --- The lead -----------------------------------------------------------------------------------


def test_lead_says_what_can_be_spent(alice, category, txn):
    budget(alice, "250.00")
    txn("-30.00", category("Dining"), date(2026, 10, 2))
    headline, lines = lead(alice)
    assert headline == "You can spend about $55.00 today."
    assert lines == ["$220.00 is left in your budgets, with 3 days to go."]


def test_lead_names_the_budget_furthest_over(alice, category, txn):
    budget(alice, "50.00")
    budget(alice, "100.00", "Groceries")
    txn("-80.00", category("Dining"), date(2026, 10, 2))
    txn("-190.00", category("Groceries"), date(2026, 10, 2))
    headline, lines = lead(alice)
    assert headline == "You're $120.00 over this month's budgets with 3 days to go."
    assert lines == ["Groceries is $90.00 over, and 1 more is over."]


def test_lead_without_budgets(alice, category, txn):
    txn("-30.00", category("Dining"), date(2026, 10, 2))
    assert lead(alice) == ("You've spent $30.00 so far this month.", [])


def test_lead_when_more_came_back_than_was_spent(alice, category, txn):
    txn("-30.00", category("Dining"), date(2026, 10, 2))
    txn("50.00", category("Dining"), date(2026, 10, 5))
    headline, _ = lead(alice)
    assert headline == "You've had $20.00 more back than you've spent this month."


def test_lead_says_what_comes_before_the_next_pay(alice):
    pay(alice, day=date(2026, 10, 29))
    assert lead(alice)[1] == ["$1,450.00 comes in tomorrow, and no bills are due before."]
    bill(alice, "Phone", TODAY, "45.00")
    assert lead(alice)[1] == ["$1,450.00 comes in tomorrow, after $45.00 of bills."]


# --- Questions and the page ---------------------------------------------------------------------


def test_questions_follow_the_month(alice, category, txn):
    assert questions(alice)[0] == "Suggest budgets from what I usually spend."
    budget(alice, "50.00")
    txn("-80.00", category("Dining"), date(2026, 10, 2))
    assert questions(alice)[0] == "Why is Dining over budget this month?"
    assert len(questions(alice)) == 3


def test_ask_box_only_with_ai_on(client, alice):
    from apps.ai.tests.conftest import make_key, make_settings

    client.force_login(alice)
    html = client.get(reverse("home")).content.decode()
    assert "data-ask-form" not in html and "data-ask=" not in html
    make_key(alice)
    make_settings(alice, enabled=True)
    html = client.get(reverse("home")).content.decode()
    assert "data-ask-form" in html
    assert 'data-ask="How am I doing this month?"' in html


def test_a_card_question_names_a_category_and_nothing_else():
    from apps.insights import cards
    from apps.insights.models import CardKind

    card = cards.Card(CardKind.BUDGET_PACE, "k", 2, "t", "x", figures={"category": "Dining"})
    assert card.question == "Why is Dining so high this month, and what could I change?"
    merchant = cards.Card(CardKind.RECURRING, "k", 2, "t", "Netflix went up", figures={})
    assert "Netflix" not in merchant.question
    assert cards.Card(CardKind.RECONNECT, "k", 2, "t", "x").question == ""
