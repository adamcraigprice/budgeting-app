"""Totals that can fall below zero (refunds, an overdrawn account, a card paid past its balance)
are written −$50.00 on every page, never $-50.00 (ISSUE-704, ISSUE-602)."""

import json
from datetime import date

import pytest
from django.urls import reverse

from apps.banking.models import Account, BalanceSnapshot
from apps.budgets.models import Budget
from apps.budgets.periods import Period, Span
from apps.insights import checkins, summaries
from apps.insights.models import CheckIn, CheckInKind, WrittenBy

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 28)


@pytest.fixture
def pages(client, alice, chequing, category, txn, older, monkeypatch):
    """pages(name, **query) is that page's HTML for a user with more refunds than purchases in
    August, September and October, an overdrawn account and a card paid past what was owed."""
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args, **kwargs: TODAY)
    dining = category("Dining")
    for month in (8, 9, 10):
        txn("-20.00", dining, date(2026, month, 5))
        txn("91.03", dining, date(2026, month, 20))
        txn("91.03", dining, date(2026, month, 27))
        txn("-10.00", category("Groceries"), date(2026, month, 27))
    txn("-30.00", dining, date(2026, 10, 27))
    Budget.objects.create(
        user=alice, category=dining, period="monthly", amount="100.00", start_date="2026-01-01"
    )
    card = Account.objects.create(user=alice, name="Visa", type="credit_card")
    for account, balance in ((chequing, "-50.00"), (card, "-20.00")):
        BalanceSnapshot.objects.create(
            user=alice, account=account, date=TODAY, balance=balance, currency="CAD"
        )
    client.force_login(alice)

    def get(url, **query):
        response = client.get(url if "/" in url else reverse(url), query)
        assert response.status_code == 200
        html = response.content.decode()
        assert "$-" not in html and "−−" not in html
        return html

    return get


def test_an_overdrawn_account_and_an_overpaid_card(pages):
    html = pages("net_worth")
    assert '<dt>Assets</dt><dd class="nowrap">−$50.00</dd>' in html
    assert '<dt>Debt</dt><dd class="nowrap">−$20.00</dd>' in html
    # By type: what each adds to net worth, so an overpaid card adds.
    assert '<td>Debt</td><td class="num">$20.00</td>' in html
    # Each amount in one piece: the minus was left at the end of a line.
    note = '<span class="nowrap">−$50.00</span> in assets, <span class="nowrap">−$20.00</span> owed'
    assert note in pages("home")
    runway = pages("runway")
    assert '<td class="num">−$50.00</td>' in runway and '<td class="num">$20.00</td>' in runway
    assert "−$101.37 a month on average" in runway  # July had nothing


def test_more_refunds_than_spending(pages):
    # Dining in October: $20.00 and $30.00 out, $182.06 back.
    assert "−$132.06 of $100.00" in " ".join(pages("budget_list", view="monthly").split())
    week = pages("budget_list", view="weekly")
    assert '<dt>Spent</dt><dd class="nowrap">−$61.03</dd>' in week
    home = pages("home")
    assert "−$132.06 of $100.00 budgeted" in home
    assert '<dd class="nowrap">−$122.06</dd>' in home  # the month's spending, groceries counted
    trends = pages("trends")
    assert 'spend <strong class="nowrap">−$122.06</strong>' in trends
    assert '<td class="num">−$152.06</td>' in trends  # September


def test_a_refund_for_last_months_purchase(pages, category, txn):
    transit = category("Transit")
    txn("-25.00", transit, date(2026, 9, 28))
    txn("40.00", transit, date(2026, 10, 2))
    html = pages("trends")
    assert '<td>Transit</td><td class="num">$25.00</td><td class="num">−$40.00</td>' in html
    # The dining refunds count too, as in the projection above it (ISSUE-706).
    assert 'spend <strong class="nowrap">−$162.06</strong>' in html
    assert "Spent −$162.06 in October 2026, down $35.00" in html


@pytest.mark.parametrize("kind", CheckInKind.values)
def test_a_check_in_or_summary_after_refunds(pages, alice, kind):
    monthly = kind == CheckInKind.MONTHLY
    span = Span.containing(Period.MONTHLY if monthly else Period.WEEKLY, date(2026, 10, 25))
    build = summaries.numbers if monthly else checkins.numbers
    saved = CheckIn.objects.create(
        user=alice,
        kind=kind,
        period_start=span.start,
        period_end=span.end,
        numbers=json.dumps(build(alice, span, TODAY)),
        text="A week.",
        written_by=WrittenBy.TEMPLATE,
    )
    html = pages(saved.get_absolute_url())
    assert '<td class="num">−$132.06</td>' in html  # Dining against its budget
    if monthly:
        assert "−$152.06 in September" in html
