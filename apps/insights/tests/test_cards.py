from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.budgets.models import Budget, FundAdjustment, FundKind, SinkingFund
from apps.core.audit import Actor
from apps.insights import cards
from apps.insights.models import CardKind, InsightCard
from apps.plaid_sync.models import PlaidItem
from apps.plaid_sync.tests.conftest import make_credentials
from apps.planning.models import ContributionRoom, RecurringExpense

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 28)  # a Wednesday; this week is 26 Oct to 1 Nov


def kinds(found):
    return [card.kind for card in found]


class TestBudgets:
    def test_on_pace_to_overspend_this_week(self, alice, category, txn):
        Budget.objects.create(
            user=alice,
            category=category("Dining"),
            period="weekly",
            amount="100.00",
            start_date=date(2026, 1, 1),
        )
        txn("-60.00", category("Dining"), date(2026, 10, 27))  # 60 in 3 days: 140 a week
        (card,) = cards.budget_cards(alice, TODAY)
        assert (card.kind, card.severity) == (CardKind.BUDGET_PACE, cards.WARNING)
        assert (
            card.text
            == "Dining: $60.00 of $100.00 with 4 days left. At this pace it ends near $140.00."
        )
        assert card.key.startswith("2026-10-26:")
        assert card.figures["category"] == "Dining" and card.figures["spent"] == "60.00"

    def test_under_half_spent_is_left_alone(self, alice, category, txn):
        Budget.objects.create(
            user=alice,
            category=category("Dining"),
            period="monthly",
            amount="500.00",
            start_date=date(2026, 1, 1),
        )
        txn("-240.00", category("Dining"), date(2026, 10, 2))  # pace 265, under budget
        assert cards.budget_cards(alice, TODAY) == []
        txn("-20.00", category("Dining"), date(2026, 10, 3))  # 260 of 500, pace 288
        assert cards.budget_cards(alice, TODAY) == []

    def test_over_budget_is_an_alert(self, alice, category, txn):
        Budget.objects.create(
            user=alice,
            category=category("Dining"),
            period="monthly",
            amount="250.00",
            start_date=date(2026, 1, 1),
        )
        txn("-280.00", category("Dining"), date(2026, 10, 2))
        (card,) = cards.budget_cards(alice, TODAY)
        assert card.severity == cards.ALERT
        assert card.text == "Dining: $280.00 of $250.00, $30.00 over with 3 days left."


class TestCategoryUp:
    def test_up_25_percent_and_50_dollars(self, alice, category, txn, older):
        txn("-100.00", category("Groceries"), date(2026, 9, 10))
        txn("-160.00", category("Groceries"), date(2026, 10, 10))  # +60, +60%
        txn("-100.00", category("Dining"), date(2026, 9, 10))
        txn("-140.00", category("Dining"), date(2026, 10, 10))  # +40: not enough dollars
        txn("-300.00", category("Shopping"), date(2026, 9, 10))
        txn("-360.00", category("Shopping"), date(2026, 10, 10))  # +20%: not enough share
        (card,) = cards.category_cards(alice, TODAY)
        assert card.title == "Groceries is up on last month"
        assert "$60.00 (60.0%) more than all of September ($100.00)" in card.text

    def test_a_month_the_transactions_only_end_with_is_no_comparison(self, alice, category, txn):
        txn("-25.04", category("Groceries"), date(2026, 9, 28))
        txn("-323.73", category("Groceries"), date(2026, 10, 10))
        assert cards.category_cards(alice, TODAY) == []


class TestProjection:
    def test_over_the_plan(self, alice, category, txn):
        Budget.objects.create(
            user=alice,
            category=category("Dining"),
            period="monthly",
            amount="100.00",
            start_date=date(2026, 1, 1),
        )
        txn("-150.00", category("Dining"), date(2026, 10, 5))
        (card,) = cards.projection_cards(alice, TODAY)
        assert card.kind == CardKind.PROJECTION
        assert card.figures["planned"] == "100.00"

    def test_with_no_pace_yet_it_says_what_is_already_spent(self, alice, category, txn):
        Budget.objects.create(
            user=alice, category=category("Dining"), amount="100.00", start_date=date(2026, 1, 1)
        )
        txn("-150.00", category("Dining"), date(2026, 10, 5))
        (card,) = cards.projection_cards(alice, TODAY)
        assert card.severity == cards.WARNING
        assert card.text == "You've spent $150.00 this month, $50.00 over your plan's $100.00."
        RecurringExpense.objects.create(
            user=alice, label="Phone", amount="45.00", start_date=date(2026, 10, 30)
        )
        (card,) = cards.projection_cards(alice, TODAY)
        assert card.text.startswith(
            "Your spending and the bills still due come to $195.00 this month, $50.00 over"
        )

    def test_quiet_until_the_plan_covers_half_of_the_month(self, alice, category, txn):
        Budget.objects.create(
            user=alice, category=category("Dining"), amount="100.00", start_date=date(2026, 1, 1)
        )
        txn("-60.00", category("Dining"), date(2026, 10, 4))
        txn("-150.00", category("Groceries"), date(2026, 10, 5))
        assert cards.projection_cards(alice, TODAY) == []
        extra = txn("-89.99", category("Dining"), date(2026, 10, 6))  # $149.99 of $299.99
        assert cards.projection_cards(alice, TODAY) == []
        extra.amount = Decimal("-90.00")  # exactly half
        extra.save()
        (card,) = cards.projection_cards(alice, TODAY)
        assert card.severity == cards.WARNING
        assert card.text == "You've spent $300.00 this month, $200.00 over your plan's $100.00."

    def test_a_planned_bill_counts_as_covered(self, alice, category, txn):
        """By its merchant: a charge from it needs no budget."""
        Budget.objects.create(
            user=alice, category=category("Dining"), amount="100.00", start_date=date(2026, 1, 1)
        )
        txn("-60.00", category("Dining"), date(2026, 10, 4))
        txn("-150.00", category("Groceries"), date(2026, 10, 5))
        RecurringExpense.objects.create(
            user=alice, label="Shop", amount="20.00", start_date=date(2026, 10, 30)
        )
        (card,) = cards.projection_cards(alice, TODAY)
        assert card.severity == cards.WARNING and "over your plan" in card.text

    def test_no_plan_no_card(self, alice, category, txn):
        txn("-150.00", category("Groceries"), date(2026, 10, 5))
        assert cards.projection_cards(alice, TODAY) == []


class TestRecurring:
    def charges(self, txn, category, amounts, merchant="Streamly", last=date(2026, 10, 20)):
        days = [last - timedelta(days=30 * n) for n in reversed(range(len(amounts)))]
        for day, amount in zip(days, amounts, strict=True):
            row = txn(amount, category("Subscriptions"), day)
            row.merchant_name = merchant
            row.save()

    def test_a_new_recurring_charge(self, alice, category, txn):
        self.charges(txn, category, ["-9.99"] * 3)
        (card,) = cards.recurring_cards(alice, TODAY)
        assert card.title == "Looks like a regular charge"  # a guess until it's confirmed
        assert card.text.startswith("Streamly: about $9.99 a month.")
        assert card.figures == {
            "change": "new",
            "amount": "9.99",
            "frequency": "monthly",
            "subscription": True,
            "confirmed": False,
        }
        assert "streamly" not in card.key.casefold()

    def test_an_older_one_isnt_new(self, alice, category, txn):
        self.charges(txn, category, ["-9.99"] * 5)  # regular since July
        assert cards.recurring_cards(alice, TODAY) == []

    def test_a_price_increase_on_a_confirmed_subscription(self, alice, category, txn):
        self.charges(txn, category, ["-9.99", "-9.99", "-9.99", "-10.99"])
        RecurringExpense.objects.create(
            user=alice,
            label="Streaming",
            merchant="Streamly",
            amount="9.99",
            start_date=date(2026, 1, 1),
            is_subscription=True,
        )
        (card,) = cards.recurring_cards(alice, TODAY)
        assert (card.title, card.severity) == ("A price went up", cards.WARNING)
        assert card.text == "Streaming went up from $9.99 to $10.99."
        assert card.figures["was"] == "9.99" and card.figures["now"] == "10.99"
        assert card.figures["confirmed"] is True

    def test_a_price_increase_on_a_guess_reads_as_one(self, alice, category, txn):
        self.charges(txn, category, ["-9.99", "-9.99", "-9.99", "-10.99"])
        card = next(c for c in cards.recurring_cards(alice, TODAY) if "went up" in c.text)
        assert card.title == "A price may have gone up"
        assert card.text == (
            "Streamly, which looks like a regular charge, went up from $9.99 to $10.99."
        )
        assert card.figures["confirmed"] is False


class TestFunds:
    def test_a_goal_behind_its_pace(self, alice):
        goal = SinkingFund.objects.create(
            user=alice,
            kind=FundKind.GOAL,
            name="Car",
            target_amount="1200.00",
            start_date=date(2026, 7, 1),
            target_date=date(2027, 6, 30),
        )
        (card,) = cards.fund_cards(alice, TODAY)
        assert card.title == "Car is behind"
        assert card.url == goal.get_absolute_url()
        assert "name" not in card.figures and card.figures["type"] == "goal"
        assert "Put by $133.34 a month to reach" in card.text and "this_month" not in card.figures

    def test_a_goal_behind_in_the_month_it_starts(self, alice):
        """It asks this month for the days it had left only, as the goal's page does."""
        SinkingFund.objects.create(
            user=alice,
            kind=FundKind.GOAL,
            name="Oven",
            target_amount="2400.00",
            start_date=TODAY - timedelta(days=5),
            target_date=date(2027, 4, 30),
        )
        (card,) = cards.fund_cards(alice, TODAY)
        first, later = card.figures["this_month"], card.figures["per_month"]
        assert f"Put by ${first} this month, then ${later} a month to reach" in card.text
        assert Decimal(first) < Decimal(later)

    def test_on_track_is_fine(self, alice):
        fund = SinkingFund.objects.create(
            user=alice,
            name="Trip",
            target_amount="1200.00",
            start_date=date(2026, 7, 1),
            target_date=date(2027, 6, 30),
        )
        FundAdjustment.objects.create(user=alice, fund=fund, date=date(2026, 10, 1), amount="500")
        assert cards.fund_cards(alice, TODAY) == []


class TestRoom:
    def test_tfsa_over(self, alice):
        from apps.banking.models import Account

        tfsa = Account.objects.create(user=alice, name="TFSA", type="tfsa")
        ContributionRoom.objects.create(user=alice, kind="tfsa", year=2026, room="1000.00")
        from apps.transactions.models import Transaction

        Transaction.objects.create(
            user=alice,
            account=tfsa,
            date=date(2026, 3, 1),
            amount="1500.00",
            merchant_name="Deposit",
            kind="transfer",
        )
        (card,) = cards.room_cards(alice, TODAY)
        assert (card.kind, card.severity) == (CardKind.ROOM, cards.ALERT)
        assert card.figures["level"] == "over"


class TestGoodNews:
    def test_a_no_spend_streak(self, alice, category, txn):
        txn("-10.00", category("Dining"), date(2026, 10, 23))
        (card,) = cards.good_news_cards(alice, TODAY)
        assert card.title == "4 no-spend days in a row"
        assert card.key == "streak:2026-10-24" and card.good

    def test_no_streak_before_the_first_transaction(self, alice, category, txn):
        txn("-10.00", category("Dining"), date(2026, 10, 26))  # 26 and 27 Oct: 1 day
        assert cards.good_news_cards(alice, TODAY) == []

    def test_savings_rate_up(self, alice, category, txn, older):
        for month, spent in ((8, "-900.00"), (9, "-700.00")):
            txn("1000.00", category("Pay"), date(2026, month, 15))
            txn(spent, category("Groceries"), date(2026, month, 16))
        txn("-5.00", category("Groceries"), TODAY - timedelta(days=1))  # no streak
        (card,) = cards.good_news_cards(alice, TODAY)
        assert card.text == "You saved 30.0% of your income in September, up from 10.0% in August."

    def test_a_month_that_only_began_near_its_end_is_no_comparison(self, alice, category, txn):
        for day, spent in ((date(2026, 8, 28), "-900.00"), (date(2026, 9, 15), "-700.00")):
            txn("1000.00", category("Pay"), day)
            txn(spent, category("Groceries"), day)
        txn("-5.00", category("Groceries"), TODAY - timedelta(days=1))  # no streak
        assert cards.good_news_cards(alice, TODAY) == []

    def test_no_good_news_while_spending_more_than_came_in(self, alice, category, txn):
        for month, spent in ((8, "-1300.00"), (9, "-1100.00")):
            txn("1000.00", category("Pay"), date(2026, month, 15))
            txn(spent, category("Groceries"), date(2026, month, 16))
        txn("-5.00", category("Groceries"), TODAY - timedelta(days=1))  # no streak
        assert cards.good_news_cards(alice, TODAY) == []


class TestReconnect:
    def test_an_item_needing_login(self, alice):
        item = PlaidItem.objects.create(
            user=alice,
            credentials=make_credentials(alice),
            item_id="item-1",
            access_token="access-sandbox-x",
            institution_name="Tangerine",
            status="login_required",
        )
        (card,) = cards.reconnect_cards(alice, TODAY)
        assert card.title == "Reconnect Tangerine"
        assert card.figures == {"reason": "login_required"}
        assert str(item.pk) in card.url


class TestOrderAndDismissal:
    def setup_cards(self, alice, category, txn):
        Budget.objects.create(
            user=alice,
            category=category("Dining"),
            period="monthly",
            amount="250.00",
            start_date=date(2026, 1, 1),
        )
        txn("-280.00", category("Dining"), date(2026, 10, 2))  # over: alert
        txn("-5.00", category("Groceries"), date(2026, 9, 2))
        txn("-5.00", category("Groceries"), date(2026, 10, 24))  # a no-spend streak since

    def test_highest_severity_first(self, alice, category, txn):
        self.setup_cards(alice, category, txn)
        found = cards.insights_for(alice, TODAY)
        severities = [card.severity for card in found.cards]
        assert severities == sorted(severities, reverse=True)
        assert found.cards[0].kind == CardKind.BUDGET_PACE
        assert found.cards[-1].kind == CardKind.GOOD_NEWS

    def test_a_dismissed_card_stays_gone_for_its_period(self, alice, category, txn):
        self.setup_cards(alice, category, txn)
        first = cards.insights_for(alice, TODAY).cards[0]
        cards.dismiss(Actor.for_user(alice), first)
        cards.dismiss(Actor.for_user(alice), first)  # twice is fine
        assert InsightCard.objects.filter(user=alice).count() == 1
        found = cards.insights_for(alice, TODAY)
        assert (first.kind, first.key) not in {(c.kind, c.key) for c in found.cards}
        assert [c.key for c in found.dismissed] == [first.key]
        # Next month the budget's period key is new, so the card can come back.
        txn("-300.00", category("Dining"), date(2026, 11, 2))
        later = cards.insights_for(alice, date(2026, 11, 3))
        assert CardKind.BUDGET_PACE in kinds(later.cards)

    def test_top_three(self, alice, category, txn):
        self.setup_cards(alice, category, txn)
        found = cards.Insights(cards=list(range(5)), dismissed=[])
        assert found.top == [0, 1, 2] and found.more == 2

    def test_another_users_dismissal_doesnt_count(self, alice, bob, category, txn):
        self.setup_cards(alice, category, txn)
        card = cards.insights_for(alice, TODAY).cards[0]
        InsightCard.objects.create(
            user=bob, kind=card.kind, period_key=card.key, dismissed_at=timezone.now()
        )
        assert card.key in [c.key for c in cards.insights_for(alice, TODAY).cards]


def test_amounts_are_decimal_text():
    assert cards._dollars(Decimal("1234.5")) == "$1,234.50"
