"""Home: the key numbers row, the "Needs you" list and what left the page."""

import re
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.ai import proposals
from apps.ai.models import AIProposal, AISettings, Suggestion
from apps.ai.tests.conftest import make_key, make_settings
from apps.banking.models import Account, BalanceSnapshot
from apps.budgets import rollover
from apps.budgets.models import Budget
from apps.core.templatetags.money import money
from apps.imports.models import BatchStatus, ImportBatch, ImportGroup
from apps.insights import cards, home
from apps.insights.models import CheckIn
from apps.plaid_sync.models import ItemStatus, PlaidItem
from apps.plaid_sync.tests.conftest import make_credentials, make_item
from apps.planning.models import ContributionRoom
from apps.transactions.models import Category, Transaction

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 28)


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args, **kwargs: TODAY)


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


def page(client, **query):
    response = client.get(reverse("home"), query)
    assert response.status_code == 200
    return response.content.decode()


def stat(html, label):
    """The key number under `label`: its link and the text of its values, tags stripped."""
    found = re.search(
        rf'<div class="stat">\s*<dt><a href="([^"]+)">{label}</a></dt>(.*?)</div>', html, re.S
    )
    assert found, label
    return found.group(1), " ".join(re.sub(r"<[^>]+>", " ", found.group(2)).split())


def need_keys(html):
    return re.findall(r'data-need="([a-z]+)"', html)


def need(html, key):
    found = re.search(rf'<li class="need[^"]*" data-need="{key}">(.*?)</li>', html, re.S)
    assert found, key
    return found.group(1)


def budget(user, amount="250.00", name="Dining"):
    return Budget.objects.create(
        user=user,
        category=Category.objects.get(user=user, name=name),
        period="monthly",
        amount=amount,
        start_date=date(2026, 1, 1),
    )


def balance(user, amount, kind="chequing", name="Savings"):
    account = Account.objects.create(user=user, name=name, type=kind)
    BalanceSnapshot.objects.create(
        user=user, account=account, date=TODAY, balance=Decimal(amount), currency="CAD"
    )
    return account


def waiting_import(user, groups=1):
    made = []
    for n in range(groups):
        group = ImportGroup.objects.create(user=user)
        ImportBatch.objects.create(
            user=user,
            group=group,
            account=Account.objects.create(user=user, name=f"Imported {n}", type="chequing"),
            parser="bmo_bank",
            file_sha256=str(n) * 64,
        )
        made.append(group)
    return made


def ai_on(user):
    make_key(user)
    make_settings(user, enabled=True)


def proposal(user):
    arguments = {"category": "Dining", "amount": "250", "period": "monthly"}
    [saved] = proposals.save(
        user, None, None, [proposals.draft(user, "set_category_budget", arguments)]
    )
    return saved


def suggestion(user):
    account = Account.objects.create(user=user, name="Card", type="credit_card")
    row = Transaction.objects.create(
        user=user,
        account=account,
        date=date(2026, 10, 20),
        amount=Decimal("-12.00"),
        currency="CAD",
        merchant_name="Wdgt Wrld",
        kind="expense",
    )
    return Suggestion.objects.create(
        user=user, transaction=row, category=Category.objects.get(user=user, name="Shopping")
    )


def checkin(user, start=date(2026, 10, 19), kind="weekly"):
    return CheckIn.objects.create(
        user=user,
        kind=kind,
        period_start=start,
        period_end=start + timedelta(days=6),
        numbers="{}",
        text="**Quiet week.**",
        written_by="template",
    )


def over_tfsa_room(user):
    tfsa = Account.objects.create(user=user, name="My TFSA", type="tfsa")
    ContributionRoom.objects.create(user=user, kind="tfsa", year=2026, room=Decimal("7000.00"))
    Transaction.objects.create(
        user=user,
        account=tfsa,
        date=date(2026, 1, 10),
        amount=Decimal("7700.00"),
        currency="CAD",
        merchant_name="Deposit",
        kind="income",
    )


def detected_subscription(user):
    visa = Account.objects.create(user=user, name="Visa", type="credit_card")
    subscriptions = Category.objects.get(user=user, name="Subscriptions")
    for month in (8, 9, 10):
        Transaction.objects.create(
            user=user,
            account=visa,
            date=date(2026, month, 3),
            amount=Decimal("-18.99"),
            currency="CAD",
            merchant_name="Netflix",
            category=subscriptions,
            kind="expense",
        )


def needs_reconnect(user):
    item = make_item(make_credentials(user))
    PlaidItem.objects.filter(pk=item.pk).update(status=ItemStatus.LOGIN_REQUIRED)
    return item


class TestKeyNumbers:
    def test_a_new_user_sees_an_empty_state_for_each(self, signed_in):
        html = page(signed_in)
        assert stat(html, "Safe to spend today") == (
            reverse("budget_list"),
            "– Set a budget to see this",
        )
        assert stat(html, "Spent this month") == (reverse("budget_list"), "$0.00 No budgets yet")
        assert stat(html, "Month-end projection") == (
            reverse("trends"),
            "– No spending to project yet",
        )
        assert stat(html, "Net worth") == (
            reverse("net_worth"),
            "– Add an account balance to see this",
        )
        assert 'id="needs-heading"' not in html and 'id="insights-heading"' not in html
        assert "No spending in October 2026." in html

    def test_safe_to_spend_and_spent_against_budgets(self, signed_in, alice, category, txn):
        budget(alice)
        txn("-30.00", category("Dining"), date(2026, 10, 2))
        txn("-12.00", category("Groceries"), date(2026, 10, 3))  # no budget
        html = page(signed_in)
        per_day = rollover.today_for(alice, TODAY).total_per_day
        assert per_day == Decimal("55.00")  # $220 left over 4 days
        assert stat(html, "Safe to spend today")[1] == f"${money(per_day)} across your budgets"
        assert stat(html, "Spent this month")[1] == (
            "$42.00 $30.00 of $250.00 budgeted, $12.00 outside your budgets"
        )
        assert "Spent $42.00 in October 2026." in html  # the table below says the same

    def test_spending_over_the_budgets_is_marked(self, signed_in, alice, category, txn):
        budget(alice)
        txn("-280.00", category("Dining"), date(2026, 10, 2))
        html = page(signed_in)
        assert '<span class="over">$280.00 of $250.00 budgeted</span>' in html
        assert stat(html, "Safe to spend today")[1].startswith("$0.00")

    def test_spent_without_budgets_is_the_months_spending(self, signed_in, category, txn):
        txn("-30.00", category("Dining"), date(2026, 10, 2))
        assert stat(page(signed_in), "Spent this month")[1] == "$30.00 No budgets yet"

    def test_projection(self, signed_in, category, txn, older):
        txn("-30.00", category("Dining"), date(2026, 10, 2))
        link, text = stat(page(signed_in), "Month-end projection")
        assert link == reverse("trends")
        assert text == "$30.00 at your usual pace"

    def test_a_plan_that_leaves_most_of_the_month_out(self, signed_in, alice, category, txn, older):
        """The number and Trends say how much the plan covers, never "over", and no card does."""
        Budget.objects.create(
            user=alice, category=category("Dining"), amount="100.00", start_date=date(2026, 1, 1)
        )
        txn("-60.00", category("Dining"), date(2026, 10, 2))
        txn("-150.00", category("Groceries"), date(2026, 10, 3))
        html = page(signed_in)
        assert stat(html, "Month-end projection")[1] == (
            "$210.00 your plan covers $60.00 of the $210.00 spent so far. Add budgets"
        )
        assert "over your plan" not in html and "over plan" not in html
        assert '<dd class="nowrap">$210.00</dd>' in html  # not in red
        trends = signed_in.get(reverse("trends")).content.decode()
        assert "covers $60.00 of the $210.00 spent so far: only Dining has a budget." in trends
        assert reverse("budget_create") in trends and "the $100.00 your" not in trends
        # Half of it covered: as before.
        txn("-90.00", category("Dining"), date(2026, 10, 4))
        html = page(signed_in)
        assert stat(html, "Month-end projection")[1] == "$300.00 $200.00 over your plan"
        assert "This month is heading over plan" in html

    def test_no_projection_before_a_month_of_transactions(self, signed_in, category, txn):
        txn("-30.00", category("Dining"), date(2026, 10, 2))
        html = page(signed_in)
        assert stat(html, "Month-end projection")[1] == (
            "– Needs a month of transactions. Import older statements to see it sooner"
        )
        assert "at your usual pace" not in html

    def test_net_worth(self, signed_in, alice):
        balance(alice, "1500.00")
        balance(alice, "400.00", kind="credit_card", name="Visa")
        html = page(signed_in)
        assert stat(html, "Net worth")[1] == "$1,100.00 $1,500.00 in assets, $400.00 owed"

    def test_net_worth_below_zero_shows_a_minus(self, signed_in, alice):
        balance(alice, "400.00", kind="credit_card", name="Visa")
        html = page(signed_in)
        assert '<dd class="over nowrap">−$400.00</dd>' in html

    def test_they_stay_todays_when_the_chart_shows_another_month(
        self, signed_in, alice, category, txn
    ):
        budget(alice)
        txn("-30.00", category("Dining"), date(2026, 10, 2))
        txn("-99.00", category("Dining"), date(2026, 9, 2))
        html = page(signed_in, month="2026-09")
        assert "Spent $99.00 in September 2026." in html  # the chart's month
        assert stat(html, "Spent this month")[1] == "$30.00 $30.00 of $250.00 budgeted"
        assert "$99.00" not in stat(html, "Month-end projection")[1]

    def test_never_another_users_numbers(self, signed_in, bob):
        budget(bob, "333.00")
        account = balance(bob, "8888.00")
        Transaction.objects.create(
            user=bob,
            account=account,
            date=date(2026, 10, 2),
            amount=Decimal("-777.00"),
            currency="CAD",
            merchant_name="Shop",
            category=Category.objects.get(user=bob, name="Dining"),
            kind="expense",
        )
        html = page(signed_in)
        assert "$777" not in html and "$8,888" not in html and "$333" not in html
        assert stat(html, "Net worth")[1].startswith("–")


class TestNeedsYou:
    def test_absent_when_nothing_waits(self, signed_in, alice, category, txn):
        budget(alice)
        txn("-30.00", category("Dining"), date(2026, 10, 2))
        html = page(signed_in)
        assert 'id="needs-heading"' not in html and need_keys(html) == []

    def test_one_line_each_in_order(self, signed_in, alice):
        ai_on(alice)
        item = needs_reconnect(alice)
        [group] = waiting_import(alice)
        proposal(alice)
        suggestion(alice)
        unread = checkin(alice)
        over_tfsa_room(alice)
        detected_subscription(alice)
        html = page(signed_in)
        assert need_keys(html) == [
            "reconnect",
            "imports",
            "proposals",
            "suggestions",
            "uncategorized",  # the TFSA deposit
            "checkin",
            "room",
            "subscriptions",
        ]
        line = need(html, "reconnect")
        assert "needs you to sign in again" in line
        assert f'href="{reverse("plaid_reconnect", args=[item.pk])}">Reconnect</a>' in line
        line = need(html, "imports")
        assert "1 import is waiting for your review." in line
        assert f'href="{group.get_absolute_url()}">Review</a>' in line
        line = need(html, "proposals")
        assert "1 proposed change is waiting for your OK." in line
        assert f'href="{reverse("ai_proposals")}">Review</a>' in line
        line = need(html, "suggestions")
        assert "1 category suggestion to accept or dismiss." in line
        assert f'href="{reverse("ai_suggestions")}">Review</a>' in line
        line = need(html, "checkin")
        assert "Your weekly check-in is ready: Week of Oct 19 – 25, 2026." in line
        assert f'href="{unread.get_absolute_url()}">Read it</a>' in line
        line = need(html, "room")
        assert "Over your TFSA room by $700.00" in line
        assert f'href="{reverse("contribution_room")}">See room</a>' in line
        assert 'class="need error" data-need="room"' in html
        line = need(html, "subscriptions")
        assert "1 subscription detected, not yet confirmed." in line
        assert f'href="{reverse("recurring")}#detected">Review</a>' in line
        # One action a line.
        assert html.count('<li class="need') == 8
        assert all(need(html, key).count("<a ") == 1 for key in need_keys(html))

    def test_never_another_users(self, signed_in, bob):
        ai_on(bob)
        needs_reconnect(bob)
        waiting_import(bob)
        proposal(bob)
        suggestion(bob)
        checkin(bob)
        over_tfsa_room(bob)
        detected_subscription(bob)
        html = page(signed_in)
        assert need_keys(html) == [] and 'id="needs-heading"' not in html

    def test_several_imports_go_to_the_list(self, signed_in, alice):
        waiting_import(alice, groups=2)
        line = need(page(signed_in), "imports")
        assert "2 imports are waiting for your review." in line
        assert f'href="{reverse("import_list")}"' in line

    def test_reviewed_imports_dont_wait(self, signed_in, alice):
        waiting_import(alice)
        ImportBatch.objects.filter(user=alice).update(status=BatchStatus.COMMITTED)
        assert "imports" not in need_keys(page(signed_in))

    def test_ai_lines_only_with_ai_on(self, signed_in, alice):
        ai_on(alice)
        proposal(alice)
        suggestion(alice)
        waiting_import(alice)
        assert need_keys(page(signed_in)) == ["imports", "proposals", "suggestions"]
        AISettings.objects.filter(user=alice).update(enabled=False)
        # The row the suggestion was for still needs a category, so the page says that instead.
        assert need_keys(page(signed_in)) == ["imports", "uncategorized"]

    def test_transactions_without_a_category(self, signed_in, category, txn):
        txn("-30.00", None, date(2026, 10, 2))
        line = need(page(signed_in), "uncategorized")
        assert "1 transaction needs a category." in line and ">Sort it</a>" in line
        txn("-12.00", None, date(2026, 10, 3))
        txn("-9.00", category("Dining"), date(2026, 10, 3))
        line = need(page(signed_in), "uncategorized")
        assert "2 transactions need a category." in line
        url = reverse("transaction_list") + "?category=none"
        assert f'href="{url}">Sort them</a>' in line

    def test_decided_and_stale_proposals_dont_wait(self, signed_in, alice):
        ai_on(alice)
        saved = proposal(alice)
        proposals.reject(alice, saved)
        assert "proposals" not in need_keys(page(signed_in))
        stale = proposal(alice)
        old = timezone.now() - timedelta(days=proposals.EXPIRY_DAYS + 1)
        AIProposal.objects.filter(pk=stale.pk).update(created_at=old)
        assert "proposals" not in need_keys(page(signed_in))

    def test_a_read_checkin_doesnt_wait(self, signed_in, alice):
        unread = checkin(alice)
        assert "checkin" in need_keys(page(signed_in))
        signed_in.get(unread.get_absolute_url())  # opening it marks it read
        assert "checkin" not in need_keys(page(signed_in))

    def test_a_monthly_summary_comes_before_the_weekly(self, signed_in, alice):
        checkin(alice)
        checkin(alice, start=date(2026, 9, 1), kind="monthly")
        line = need(page(signed_in), "checkin")
        assert "Your September 2026 summary is ready." in line

    def test_a_reconnect_isnt_shown_twice(self, signed_in, alice):
        """Not by base.html's notice, and not again as an insight card."""
        item = needs_reconnect(alice)
        html = page(signed_in)
        assert 'aria-label="Bank connections that need you"' not in html
        assert html.count(reverse("plaid_reconnect", args=[item.pk])) == 1
        # Other pages keep the notice.
        other = signed_in.get(reverse("account_list")).content.decode()
        assert 'aria-label="Bank connections that need you"' in other


class TestInsights:
    def test_top_cards_skip_what_needs_you_covers(self):
        def card(kind, n):
            return cards.Card(kind, f"k{n}", cards.ALERT, f"Card {n}", "Text")

        every = [
            card("reconnect", 0),
            card("room", 1),
            card("budget_pace", 2),
            card("projection", 3),
            card("good_news", 4),
            card("category_up", 5),
        ]
        top = home.top_cards(cards.Insights(every, []))
        assert [c.title for c in top] == ["Card 2", "Card 3", "Card 4"]

    def test_see_all_counts_every_card(self, signed_in, monkeypatch):
        many = [
            cards.Card("reconnect", "r", cards.ALERT, "Reconnect card", "Text"),
            *(cards.Card("good_news", f"k{n}", cards.GOOD, f"Card {n}", "Text") for n in range(2)),
        ]
        monkeypatch.setattr(cards, "every_card", lambda *args, **kwargs: list(many))
        html = page(signed_in)
        assert "Card 0" in html and "Card 1" in html and "Reconnect card" not in html
        assert "See all 3" in html


class TestWhatLeftThePage:
    def test_the_other_charts_and_old_cards_are_gone(self, signed_in, alice, category, txn):
        budget(alice)
        txn("-30.00", category("Dining"), date(2026, 10, 2))
        txn("2000.00", category("Pay"), date(2026, 10, 2))
        html = page(signed_in)
        assert 'x-data="categoryDonut"' in html
        for gone in (
            "spendingOverTime",
            "incomeExpenses",
            "Spending over time",
            "Income vs expenses",
            'id="safe-heading"',
            'id="projection-heading"',
            'id="room-heading"',
            'id="subscriptions-heading"',
            'id="checkin-heading"',
        ):
            assert gone not in html, gone

    def test_the_checklist_stays_above_the_numbers(self, signed_in):
        html = page(signed_in)
        assert "Getting started" in html
        assert html.index("Getting started") < html.index('id="numbers-heading"')
