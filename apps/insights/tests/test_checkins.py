import json
import re
from datetime import date
from decimal import Decimal
from html import unescape

import pytest
from django.db import connection

from apps.ai import prompt_data
from apps.ai.models import CallStatus, LLMCallLog
from apps.ai.providers import ProviderError, RateLimited
from apps.ai.tests.conftest import reply
from apps.budgets.models import Budget
from apps.core.models import AuditEvent
from apps.core.timebudget import TimeBudget
from apps.insights import checkins, cron
from apps.insights.models import CheckIn, WrittenBy
from apps.users.models import UserSettings
from apps.users.services import settings_for

pytestmark = pytest.mark.django_db

MONDAY = date(2026, 10, 26)  # the week just ended is 19 to 25 Oct
WEEK = checkins.week_ended(MONDAY)


def budget():
    return TimeBudget(60)


@pytest.fixture
def spending(alice, category, txn):
    """Three weeks of history and a week to check in on."""
    for day in (date(2026, 9, 29), date(2026, 10, 6), date(2026, 10, 13)):
        txn("-100.00", category("Dining"), day)
        txn("-50.00", category("Groceries"), day)
    txn("-180.00", category("Dining"), date(2026, 10, 20))
    txn("-40.00", category("Groceries"), date(2026, 10, 22))
    txn("-12.00", category("Transit"), date(2026, 10, 22))
    return alice


class TestDue:
    def test_the_week_just_ended(self):
        assert (WEEK.start, WEEK.end) == (date(2026, 10, 19), date(2026, 10, 25))
        assert checkins.week_ended(date(2026, 11, 1)) == WEEK  # Sunday: still the week before

    def test_due_until_handled(self, alice):
        assert checkins.due_week(alice, MONDAY) == WEEK
        UserSettings.objects.create(user=alice, last_checkin_date=WEEK.end)
        assert checkins.due_week(alice, MONDAY) is None
        assert checkins.due_week(alice, date(2026, 11, 2)).start == date(2026, 10, 26)

    def test_a_missed_run_catches_up_only_the_latest_week(self, spending):
        UserSettings.objects.create(user=spending, last_checkin_date=date(2026, 10, 4))
        checkin = checkins.generate(spending, MONDAY, budget())
        assert checkin.period_start == WEEK.start
        assert CheckIn.objects.filter(user=spending).count() == 1
        assert settings_for(spending).last_checkin_date == WEEK.end

    def test_no_transactions_that_week_is_skipped(self, alice, category, txn):
        txn("-10.00", category("Dining"), date(2026, 10, 1))
        assert checkins.generate(alice, MONDAY, budget()) is None
        assert not CheckIn.objects.exists()
        assert settings_for(alice).last_checkin_date == WEEK.end

    def test_once_per_week(self, spending):
        assert checkins.generate(spending, MONDAY, budget()) is not None
        assert checkins.generate(spending, date(2026, 10, 27), budget()) is None
        assert CheckIn.objects.filter(user=spending).count() == 1


class TestNumbers:
    def test_the_week_against_its_average(self, spending):
        data = checkins.numbers(spending, WEEK, MONDAY)
        assert data["week"] == {"start": "2026-10-19", "end": "2026-10-25"}
        assert data["spent"] == "232.00"
        # The first transaction's week (28 Sep) to the week before: 3 weeks of 150.
        assert data["weeks_averaged"] == 3
        assert (data["average_week"], data["change"], data["direction"]) == (
            "150.00",
            "82.00",
            "up",
        )
        assert data["change_percent"] == "54.7"
        assert data["top_categories"] == [
            {
                "category": "Dining",
                "spent": "180.00",
                "average_week": "100.00",
                "change": "80.00",
                "direction": "up",
            },
            {
                "category": "Groceries",
                "spent": "40.00",
                "average_week": "50.00",
                "change": "10.00",
                "direction": "down",
            },
            {
                "category": "Transit",
                "spent": "12.00",
                "average_week": "0.00",
                "change": "12.00",
                "direction": "up",
            },
        ]
        assert data["no_spend_days"] == 5

    def test_budgets_for_the_week(self, spending, category):
        Budget.objects.create(
            user=spending,
            category=category("Dining"),
            period="weekly",
            amount="150.00",
            start_date=date(2026, 1, 1),
        )
        rows = checkins.numbers(spending, WEEK, MONDAY)["budgets"]
        assert rows["over"] == 1 and rows["under"] == 0
        assert rows["rows"][0] == {
            "category": "Dining",
            "period": "This week",
            "budget": "150.00",
            "approximate": False,
            "spent": "180.00",
            "over": True,
            "difference": "30.00",
        }

    def test_a_months_budget_counts_the_month_so_far(self, spending, category):
        # The week's $180.00 is over a week's share of it ($115.07), and the month is fine.
        Budget.objects.create(
            user=spending,
            category=category("Dining"),
            period="monthly",
            amount="500.00",
            start_date=date(2026, 1, 1),
        )
        budgets = checkins.numbers(spending, WEEK, MONDAY)["budgets"]
        (row,) = budgets["rows"]
        assert (row["period"], row["over"]) == ("October so far", False)
        assert (row["spent"], row["budget"], row["difference"]) == ("380.00", "500.00", "120.00")
        assert not row["approximate"] and (budgets["under"], budgets["over"]) == (1, 0)

    def test_a_budget_says_what_was_carried_in(self, spending, category):
        Budget.objects.create(
            user=spending,
            category=category("Dining"),
            period="weekly",
            amount="150.00",
            start_date=date(2026, 1, 1),
            rollover_mode="carry_forward",
            rollover_since=date(2026, 10, 12),
        )
        data = checkins.numbers(spending, WEEK, MONDAY)
        (row,) = data["budgets"]["rows"]
        assert (row["budget"], row["over"], row["difference"]) == ("200.00", False, "20.00")
        assert row["budget_note"] == "incl. $50.00 carried in"
        # The AI gets the amount the user set, and the carry beside it.
        sent = prompt_data.checkin(data)
        (row,) = sent["budgets"]["rows"]
        assert (row["budget"], row["budget_note"]) == ("150.00", "plus $50.00 carried in")
        assert "budget_set" not in json.dumps(sent)
        assert "Budgets: 1 on track, 0 over." in checkins.template_text(data)

    @pytest.mark.parametrize("refund", ["0.00", "5.00", "30.00", "35.00"])
    def test_a_budget_an_earlier_overspend_used_up_is_neither_under_nor_over(
        self, spending, category, txn, refund
    ):
        """Groceries began the week with nothing, and "all 6 budgets are under" (ISSUE-927). A
        refund counts as nothing spent, until it's more than what's still missing (ISSUE-929)."""
        txn("-70.00", category("Shopping"), date(2026, 10, 13))
        if Decimal(refund):
            txn(refund, category("Shopping"), date(2026, 10, 21))
        for name, amount in (("Shopping", "20.00"), ("Dining", "230.00")):
            Budget.objects.create(
                user=spending,
                category=category(name),
                period="weekly",
                amount=amount,
                start_date=date(2026, 1, 1),
                rollover_mode="carry_forward" if name == "Shopping" else "none",
                rollover_since=date(2026, 10, 12) if name == "Shopping" else None,
            )
        data = checkins.numbers(spending, WEEK, MONDAY)
        budgets = prompt_data.checkin(data)["budgets"]
        if refund == "35.00":  # $20.00 less $50.00 leaves $30.00 to make up
            assert (budgets["under"], budgets["over"], "nothing_left" in budgets) == (2, 0, False)
            assert "Budgets: 2 on track, 0 over." in checkins.template_text(data)
            return
        assert (budgets["under"], budgets["over"], budgets["nothing_left"]) == (1, 0, 1)
        dining, shopping = sorted(budgets["rows"], key=lambda row: row["category"])
        assert shopping["nothing_left"] == "had nothing left after $50.00 overspent before"
        assert (shopping["budget"], shopping["difference"]) == ("20.00", "0.00")
        assert Decimal(shopping["spent"]) == -Decimal(refund)
        assert "nothing_left" not in dining
        assert (
            "Budgets: 1 on track, 0 over. Shopping had nothing left after $50.00 overspent before."
            in checkins.template_text(data)
        )

    @pytest.mark.parametrize("before, amount", [("0.00", "180.00"), ("-160.00", "220.00")])
    def test_a_budget_spent_to_the_cent_is_still_on_track(
        self, spending, category, txn, before, amount
    ):
        """Also one an earlier overspend made smaller: the week's own spending used it up."""
        carried = Decimal(before) != 0
        if carried:  # the week before: $260 of $220, which leaves $180 for this one
            txn(before, category("Dining"), date(2026, 10, 14))
        Budget.objects.create(
            user=spending,
            category=category("Dining"),
            period="weekly",
            amount=amount,
            start_date=date(2026, 1, 1),
            rollover_mode="carry_forward" if carried else "none",
            rollover_since=date(2026, 10, 12) if carried else None,
        )
        data = checkins.numbers(spending, WEEK, MONDAY)
        (row,) = data["budgets"]["rows"]
        assert row["difference"] == "0.00" and "nothing_left" not in row
        assert ("overspend" in row.get("budget_note", "")) == carried
        assert (data["budgets"]["under"], data["budgets"].get("nothing_left")) == (1, None)
        assert "Budgets: 1 on track, 0 over." in checkins.template_text(data)

    def test_a_first_week_has_no_average(self, alice, category, txn):
        txn("-20.00", category("Dining"), date(2026, 10, 21))
        data = checkins.numbers(alice, WEEK, MONDAY)
        assert data["weeks_averaged"] == 0 and "average_week" not in data
        assert "no earlier week" in checkins.template_text(data)
        assert data["projection"] is None  # five days of history say nothing about the month

    def test_a_plan_that_leaves_most_of_the_month_out(self, alice, category, txn, older):
        Budget.objects.create(
            user=alice, category=category("Dining"), amount="50.00", start_date=date(2026, 1, 1)
        )
        txn("-150.00", category("Groceries"), WEEK.start)
        txn("-20.00", category("Dining"), WEEK.start)
        data = checkins.numbers(alice, WEEK, MONDAY)
        assert data["projection"]["mostly_outside_plan"] is True
        # What's spent inside the plan, not the budget's $50: the page and the AI get the same.
        assert data["projection"]["plan_covers"] == "20.00"
        assert "planned" not in data["projection"]
        assert "direction" not in data["projection"] and "difference" not in data["projection"]
        text = checkins.template_text(data)
        assert "plan" not in text and "$50.00" not in text
        assert not any(card["kind"] == "projection" for card in data["cards"])
        assert "over_by" not in json.dumps(prompt_data.checkin(data)["projection"])

    def test_a_week_begun_near_its_end_isnt_averaged(self, alice, category, txn):
        txn("-5.00", category("Dining"), date(2026, 10, 17))  # the Saturday before
        txn("-20.00", category("Dining"), date(2026, 10, 21))
        assert checkins.numbers(alice, WEEK, MONDAY)["weeks_averaged"] == 0


class TestTemplate:
    def test_the_template_text(self, spending):
        text = checkins.template_text(checkins.numbers(spending, WEEK, MONDAY))
        assert text.startswith(
            "**You spent $232.00 this week**, $82.00 more than your average week ($150.00)."
        )

    def test_it_doesnt_say_what_the_page_lists_below(self, client, spending, category):
        for name, amount in (("Dining", "20.00"), ("Groceries", "10.00"), ("Shopping", "500.00")):
            Budget.objects.create(
                user=spending,
                category=category(name),
                period="monthly",
                amount=amount,
                start_date=date(2026, 1, 1),
            )
        checkin = checkins.generate(spending, MONDAY, budget())
        cards = [card["text"] for card in checkin.numbers_data["cards"]]
        assert len(cards) > checkins.TOP_CARDS
        assert "Budgets: 1 on track, 2 over (Dining and Groceries)." in checkin.text
        assert "No-spend days" not in checkin.text and "Top categories" not in checkin.text
        client.force_login(spending)
        html = unescape(client.get(checkin.get_absolute_url()).content.decode())
        assert "No-spend days" in html and "Top categories" in html
        assert [html.count(text) for text in cards] == [1] * len(cards)


class TestAI:
    def generate(self, user):
        return checkins.generate(user, MONDAY, budget())

    def test_ai_off_uses_the_template_without_a_call(self, spending, fake_llm):
        checkin = self.generate(spending)
        assert checkin.written_by == WrittenBy.TEMPLATE
        assert fake_llm.calls == []

    def test_ai_prose_that_quotes_the_numbers(self, ai_user, spending, fake_llm):
        fake_llm.replies = [
            reply(
                "You spent **$232.00** this week, $82.00 more than your average week.\n\n"
                "- Dining: $180.00\n\nTry a cheaper lunch next week."
            )
        ]
        checkin = self.generate(ai_user)
        assert checkin.written_by == WrittenBy.AI
        assert checkin.text.startswith("You spent **$232.00**")
        (call,) = fake_llm.calls
        request = call[3]
        assert request.max_tokens == checkins.AI_MAX_TOKENS
        sent = json.loads(request.messages[1]["content"])
        assert sent["spent"] == "$232.00" and "cards" not in sent and "insight_cards" in sent
        assert LLMCallLog.objects.get(user=ai_user).task == "summaries"

    def test_its_figures_and_dates_read_as_the_app_writes_them(self, ai_user, spending, fake_llm):
        # It said "projected at $2260.96" and "2026-10-31": the data's own way of writing them.
        fake_llm.replies = [reply("You spent $232.00 in the week to 2026-10-25.")]
        assert self.generate(ai_user).text == "You spent $232.00 in the week to Oct 25."
        sent = fake_llm.calls[0][3].messages[1]["content"]
        amounts = re.findall(r"-?\$?[\d,]+\.\d\d\b", sent)
        assert amounts and all("$" in amount for amount in amounts)

    def test_an_unverified_number_falls_back(self, ai_user, spending, fake_llm):
        fake_llm.replies = [reply("You spent about $230 this week.")]
        checkin = self.generate(ai_user)
        assert checkin.written_by == WrittenBy.TEMPLATE
        assert checkin.text.startswith("**You spent $232.00")

    def test_prose_cut_off_falls_back(self, ai_user, spending, fake_llm):
        fake_llm.replies = [reply("Spending was lower this week, and", finish_reason="length")]
        assert self.generate(ai_user).written_by == WrittenBy.TEMPLATE

    def test_a_rate_limit_falls_back_without_a_retry(self, ai_user, spending, fake_llm):
        fake_llm.replies = [RateLimited(retry_after=2)]
        checkin = self.generate(ai_user)
        assert checkin.written_by == WrittenBy.TEMPLATE
        assert len(fake_llm.calls) == 1 and fake_llm.sleeps == []
        assert LLMCallLog.objects.get(user=ai_user).status == CallStatus.RATE_LIMITED

    def test_a_provider_error_falls_back(self, ai_user, spending, fake_llm):
        fake_llm.replies = [ProviderError()]
        assert self.generate(ai_user).written_by == WrittenBy.TEMPLATE

    def test_an_answer_the_scanner_flags_falls_back(self, ai_user, spending, fake_llm):
        fake_llm.replies = [reply("You spent $232.00. Email me at someone@example.com")]
        assert self.generate(ai_user).written_by == WrittenBy.TEMPLATE

    def test_too_little_time_left_skips_the_ai(self, ai_user, spending, fake_llm):
        checkin = checkins.generate(ai_user, MONDAY, TimeBudget(checkins.AI_MIN_SECONDS - 1))
        assert checkin.written_by == WrittenBy.TEMPLATE and fake_llm.calls == []


class TestStorage:
    def test_text_and_numbers_are_encrypted_at_rest(self, spending):
        checkin = checkins.generate(spending, MONDAY, budget())
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT text, numbers FROM insights_checkin WHERE id = %s", [checkin.pk.hex]
            )
            text, numbers = cursor.fetchone()
        assert "232.00" not in text and "Dining" not in numbers
        assert checkin.numbers_data["spent"] == "232.00"

    def test_audited_as_the_system_without_values(self, spending):
        checkin = checkins.generate(spending, MONDAY, budget())
        event = AuditEvent.objects.get(object_id=str(checkin.pk))
        assert event.actor_type == "system"
        assert event.changes["text"] == {"changed": True}

    def test_label(self, spending):
        checkin = checkins.generate(spending, MONDAY, budget())
        assert checkin.label == "Week of Oct 19 – 25, 2026"


class TestCron:
    def test_registered_and_runs(self, spending, monkeypatch):
        from apps.core import cron as core_cron

        assert core_cron.jobs()["weekly_checkin"] is cron.weekly_checkin
        monkeypatch.setattr(checkins, "today_local", lambda: MONDAY)
        cron.weekly_checkin(spending, TimeBudget(240))
        cron.weekly_checkin(spending, TimeBudget(240))
        assert CheckIn.objects.filter(user=spending).count() == 1
