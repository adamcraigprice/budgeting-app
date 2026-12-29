import json
from datetime import date, timedelta

import pytest
from django.db import connection
from django.urls import reverse

from apps.ai import prompt_data
from apps.ai.models import LLMCallLog
from apps.ai.providers import RateLimited
from apps.ai.tests.conftest import reply
from apps.budgets.models import Budget, FundAdjustment, FundKind, SinkingFund
from apps.budgets.periods import Period, Span
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.core.timebudget import TimeBudget
from apps.insights import checkins, cron, summaries
from apps.insights.models import CheckIn, CheckInKind, WrittenBy
from apps.users.models import UserSettings
from apps.users.services import settings_for

pytestmark = pytest.mark.django_db

FIRST = date(2026, 11, 1)  # October has just ended
OCTOBER = Span.containing(Period.MONTHLY, date(2026, 10, 1))


def budget():
    return TimeBudget(200)


class Ticking:
    """A budget that has `seconds` left for the first `calls` checks, then none."""

    def __init__(self, calls, seconds=100):
        self.calls, self.seconds = calls, seconds

    def remaining(self):
        self.calls -= 1
        return self.seconds if self.calls >= 0 else 0


@pytest.fixture
def spending(alice, category, txn):
    """July to September at $300 a month, then October: Dining up, Groceries down, Transit new,
    and October's pay."""
    for month in (7, 8, 9):
        txn("-100.00", category("Dining"), date(2026, month, 15))
        txn("-200.00", category("Groceries"), date(2026, month, 15))
    txn("-180.00", category("Dining"), date(2026, 10, 10))
    txn("-150.00", category("Groceries"), date(2026, 10, 12))
    txn("-12.00", category("Transit"), date(2026, 10, 12))
    txn("2000.00", None, date(2026, 10, 30))
    return alice


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


def handled_through(user, day):
    UserSettings.objects.create(user=user, last_summary_date=day)


class TestDue:
    def test_backfills_from_the_first_month_covered(self, spending):
        """July's transactions start on the 15th: too little of it to sum up."""
        assert [m.start.month for m in summaries.due_months(spending, FIRST)] == [8, 9, 10]

    @pytest.mark.parametrize("day, months", [(1, [9, 10]), (7, [9, 10]), (8, [10])])
    def test_a_first_month_counts_when_it_starts_by_the_7th(
        self, alice, category, txn, day, months
    ):
        txn("-10.00", category("Dining"), date(2026, 9, day))
        assert [m.start.month for m in summaries.due_months(alice, FIRST)] == months

    def test_none_yet(self, signed_in, alice, category, txn, monkeypatch):
        """Only the end of last month is in the app: the cron, Home and Insights have nothing to
        show, and older statements imported later bring the summary."""
        txn("-25.04", category("Groceries"), date(2026, 10, 29))
        monkeypatch.setattr(checkins, "today_local", lambda: FIRST)
        cron.monthly_summary(alice, TimeBudget(240))
        assert not CheckIn.objects.exists()
        assert settings_for(alice).last_summary_date is None
        assert checkins.latest_unread(alice) is None
        assert "/insights/check-ins/" not in signed_in.get(reverse("home")).content.decode()
        assert "after your first full month" in signed_in.get(reverse("insights")).content.decode()
        txn("-10.00", category("Groceries"), date(2026, 10, 2))
        assert summaries.due_months(alice, FIRST) == [OCTOBER]

    def test_a_summary_already_written_stays(self, signed_in, alice, category, txn):
        """One for the end of a month, from before such months were skipped."""
        txn("-25.04", category("Groceries"), date(2026, 10, 29))
        data = summaries.numbers(alice, OCTOBER, FIRST) | {"transactions_start_on": "2026-10-29"}
        old = CheckIn.objects.create(
            user=alice,
            kind=CheckInKind.MONTHLY,
            period_start=OCTOBER.start,
            period_end=OCTOBER.end,
            numbers=json.dumps(data),
            text="It's your first month in the app.",
            written_by=WrittenBy.TEMPLATE,
        )
        assert summaries.generate(alice, FIRST, budget()) == []
        html = signed_in.get(old.get_absolute_url()).content.decode()
        assert "It&#x27;s your first month in the app." in html and "the last 3 days only" in html

    def test_only_the_month_after_the_last_handled(self, spending):
        handled_through(spending, date(2026, 9, 30))
        assert summaries.due_months(spending, FIRST) == [OCTOBER]
        assert summaries.due_months(spending, date(2026, 11, 30)) == [OCTOBER]
        UserSettings.objects.update(last_summary_date=OCTOBER.end)
        assert summaries.due_months(spending, date(2026, 11, 30)) == []

    def test_backfill_goes_back_twelve_months_at_most(self, alice, category, txn):
        txn("-10.00", category("Dining"), date(2024, 3, 1))
        due = summaries.due_months(alice, FIRST)
        assert len(due) == summaries.BACKFILL_MONTHS
        assert (due[0].start, due[-1].start) == (date(2025, 11, 1), date(2026, 10, 1))

    def test_nothing_without_transactions(self, alice):
        assert summaries.due_months(alice, FIRST) == []
        assert summaries.generate(alice, FIRST, budget()) == []
        assert settings_for(alice).last_summary_date is None

    def test_this_months_transactions_wait_for_the_month_to_end(self, alice, category, txn):
        txn("-10.00", category("Dining"), date(2026, 11, 3))
        assert summaries.due_months(alice, date(2026, 11, 20)) == []


class TestGenerate:
    def test_a_first_run_writes_every_month_oldest_first(self, spending):
        written = summaries.generate(spending, FIRST, budget())
        assert [s.period_start.month for s in written] == [8, 9, 10]
        assert {s.kind for s in written} == {CheckInKind.MONTHLY}
        assert settings_for(spending).last_summary_date == OCTOBER.end
        assert summaries.generate(spending, date(2026, 11, 2), budget()) == []

    def test_a_month_without_transactions_is_skipped_and_handled(self, alice, category, txn):
        txn("-10.00", category("Dining"), date(2026, 8, 3))
        txn("-10.00", category("Dining"), date(2026, 10, 3))
        written = summaries.generate(alice, FIRST, budget())
        assert [s.period_start.month for s in written] == [8, 10]
        assert settings_for(alice).last_summary_date == OCTOBER.end

    def test_a_run_out_of_time_carries_on_the_next_day(self, spending):
        assert len(summaries.generate(spending, FIRST, Ticking(2))) == 2
        assert settings_for(spending).last_summary_date == date(2026, 9, 30)
        written = summaries.generate(spending, date(2026, 11, 2), budget())
        assert [s.period_start.month for s in written] == [10]

    def test_a_deleted_summary_isnt_written_again(self, spending):
        handled_through(spending, date(2026, 9, 30))
        (summary,) = summaries.generate(spending, FIRST, budget())
        checkins.delete(Actor.for_user(spending), summary)
        assert summaries.generate(spending, date(2026, 11, 2), budget()) == []
        assert not CheckIn.objects.exists()


class TestNumbers:
    def data(self, user):
        return summaries.numbers(user, OCTOBER, FIRST)

    def test_spending_against_last_month_and_the_average(self, spending):
        data = self.data(spending)
        assert data["month"] == {"start": "2026-10-01", "end": "2026-10-31", "name": "October 2026"}
        assert data["spent"] == "342.00"
        assert data["last_month"] == {
            "name": "September",
            "spent": "300.00",
            "change": "42.00",
            "direction": "up",
            "change_percent": "14.0",
        }
        assert data["months_averaged"] == 2  # July's transactions only start on the 15th
        assert (data["average_month"], data["average_change"], data["average_direction"]) == (
            "300.00",
            "42.00",
            "up",
        )

    def test_income_and_savings_rate(self, spending):
        assert self.data(spending)["income"] == {
            "income": "2000.00",
            "saved": "1658.00",
            "rate_percent": "82.9",
            "last_month_rate_percent": None,
        }

    def test_categories_that_rose_and_fell(self, spending):
        data = self.data(spending)
        assert data["categories_up"] == [
            {
                "category": "Dining",
                "spent": "180.00",
                "last_month": "100.00",
                "change": "80.00",
                "direction": "up",
                "change_percent": "80.0",
                "notable": True,
            },
            {
                "category": "Transit",
                "spent": "12.00",
                "last_month": "0.00",
                "change": "12.00",
                "direction": "up",
                "notable": False,
            },
        ]
        assert data["categories_down"] == [
            {
                "category": "Groceries",
                "spent": "150.00",
                "last_month": "200.00",
                "change": "50.00",
                "direction": "down",
                "change_percent": "25.0",
            }
        ]

    def test_no_spend_days_count_from_the_first_transaction(self, spending, alice):
        data = self.data(spending)
        assert (data["no_spend_days"], data["days_counted"]) == (29, 31)
        july = summaries.numbers(alice, Span.containing(Period.MONTHLY, date(2026, 7, 1)), FIRST)
        assert (july["no_spend_days"], july["days_counted"]) == (16, 17)  # from 15 July

    def test_a_first_month_has_nothing_to_compare(self, alice, category, txn):
        txn("-20.00", category("Dining"), date(2026, 10, 21))
        data = self.data(alice)
        assert data["months_averaged"] == 0 and "direction" not in data["last_month"]
        assert "first month in the app" in summaries.template_text(data)

    def test_a_month_begun_near_its_end_isnt_compared_with(self, alice, category, txn):
        txn("-25.04", category("Groceries"), date(2026, 9, 28))
        txn("-323.73", category("Groceries"), date(2026, 10, 10))
        txn("2000.00", category("Pay"), date(2026, 9, 29))
        txn("2000.00", category("Pay"), date(2026, 10, 14))
        data = self.data(alice)
        assert data["months_averaged"] == 0 and data["last_month"] == {"name": "September"}
        assert data["categories_up"] == [] and data["categories_down"] == []
        assert data["income"]["last_month_rate_percent"] is None
        text = summaries.template_text(data)
        assert text.startswith(
            "**You spent $323.73 in October.** It's your first full month in the app."
        )

    def test_budgets_over_and_kept(self, spending, category):
        for name, amount in (("Dining", "150.00"), ("Groceries", "200.00")):
            Budget.objects.create(
                user=spending,
                category=category(name),
                period="monthly",
                amount=amount,
                start_date=date(2026, 1, 1),
            )
        budgets = self.data(spending)["budgets"]
        assert (budgets["over"], budgets["under"]) == (1, 1)

    @pytest.mark.parametrize("refund, kept", [(None, 1), ("5.00", 1), ("75.00", 2)])
    def test_a_budget_an_earlier_overspend_used_up_wasnt_kept(
        self, spending, category, txn, refund, kept
    ):
        """Same rows as the check-in's (ISSUE-927), a refund included (ISSUE-929)."""
        txn("-170.00", category("Shopping"), date(2026, 9, 15))
        if refund:
            txn(refund, category("Shopping"), date(2026, 10, 20))
        for name in ("Shopping", "Groceries"):
            Budget.objects.create(
                user=spending,
                category=category(name),
                period="monthly",
                amount="50.00" if name == "Shopping" else "200.00",
                start_date=date(2026, 1, 1),
                rollover_mode="carry_forward" if name == "Shopping" else "none",
                rollover_since=date(2026, 9, 1) if name == "Shopping" else None,
            )
        data = self.data(spending)
        assert (data["budgets"]["under"], data["budgets"].get("nothing_left", 0)) == (
            kept,
            2 - kept,
        )
        text = summaries.template_text(data)
        well, watch = text.split("**What to watch**")
        assert f"Budgets kept: {kept} of 2." in well
        said = "Shopping had nothing left after $120.00 overspent before."
        assert (said in watch) == (kept == 1)

    def test_every_budget_is_said_to_cover_the_month(self, spending, category):
        """A weekly budget's month was sent to the AI as "This week" (ISSUE-808)."""
        for name, period in (("Dining", "monthly"), ("Groceries", "weekly"), ("Transit", "daily")):
            Budget.objects.create(
                user=spending,
                category=category(name),
                period=period,
                amount="40.00",
                start_date=date(2026, 1, 1),
            )
        sent = prompt_data.monthly_summary(self.data(spending))["budgets"]["rows"]
        assert {row["category"]: (row["period"], row["spent"]) for row in sent} == {
            "Dining": ("October", "180.00"),
            "Groceries": ("October", "150.00"),
            "Transit": ("October", "12.00"),
        }

    def test_goals_behind_keep_their_names_for_the_user(self, spending):
        SinkingFund.objects.create(
            user=spending,
            kind=FundKind.GOAL,
            name="Car",
            target_amount="1200.00",
            start_date=date(2026, 7, 1),
            target_date=date(2027, 6, 30),
        )
        goals = self.data(spending)["goals"]
        assert goals["active"] == 1 and goals["behind"][0]["name"] == "Car"
        assert goals["behind"][0]["type"] == "goal"

    def test_a_new_recurring_charge_that_month(self, alice, category, txn):
        for day in (date(2026, 8, 20), date(2026, 9, 20), date(2026, 10, 20)):
            row = txn("-9.99", category("Subscriptions"), day)
            row.merchant_name = "Streamly"
            row.save()
        found = self.data(alice)["recurring"]
        assert found["new"] == [
            {
                "name": "Streamly",
                "amount": "9.99",
                "frequency": "monthly",
                "subscription": True,
                "confirmed": False,
            }
        ]
        text = summaries.template_text(self.data(alice))
        assert "- Looks like a regular charge: Streamly, about $9.99 a month." in text
        assert "New recurring" not in text
        # September's summary didn't know it yet.
        september = summaries.numbers(alice, OCTOBER.previous(), FIRST)
        assert september["recurring"]["new"] == []

    def test_next_month_only_for_the_latest_summary(self, spending):
        from apps.planning.models import RecurringExpense

        RecurringExpense.objects.create(
            user=spending, label="Rent", amount="900.00", start_date=date(2026, 1, 1)
        )
        assert self.data(spending)["next_month"] == {
            "name": "November",
            "bills": 1,
            "bills_total": "900.00",
            "planned": "900.00",
        }
        older = summaries.numbers(spending, OCTOBER.previous(), FIRST)
        assert older["next_month"] is None


class TestSpendingMoreThanCameIn:
    @pytest.fixture
    def overspent(self, alice, category, txn):
        for month, spent in ((8, "-10.00"), (9, "-1200.00"), (10, "-1395.92")):
            txn(spent, category("Rent"), date(2026, month, 2))
        txn("400.00", category("Pay"), date(2026, 9, 3))
        txn("660.74", category("Pay"), date(2026, 10, 3))
        goal = SinkingFund.objects.create(
            user=alice,
            kind=FundKind.GOAL,
            name="Car",
            target_amount="2000.00",
            starting_amount="900.00",
            start_date=date(2026, 7, 1),
            target_date=date(2027, 6, 30),
        )
        FundAdjustment.objects.create(
            user=alice, fund=goal, date=date(2026, 10, 9), amount="-607.61"
        )
        return alice

    def test_it_says_so_in_words(self, overspent):
        data = summaries.numbers(overspent, OCTOBER, FIRST)
        text = summaries.template_text(data)
        assert "- Income $660.74, less than you spent." in text
        watch = text.split("**What to watch**")[1]
        assert "- You spent $735.18 more than came in ($660.74 in, $1,395.92 out)." in watch
        assert "- Took $607.61 out of goals." in watch
        assert "$-" not in text and "-1" not in text and "kept" not in text

    def test_the_page_says_so_too(self, client, overspent):
        client.force_login(overspent)
        handled_through(overspent, date(2026, 9, 30))
        (summary,) = summaries.generate(overspent, FIRST, budget())
        html = client.get(summary.get_absolute_url()).content.decode()
        assert "$735.18 less than you spent" in html
        assert "Goals: $607.61 taken out; sinking funds: $0.00 put by" in html
        assert "$-" not in html and "% kept" not in html

    def test_a_better_month_after_one(self, alice, category, txn, older):
        txn("-1200.00", category("Rent"), date(2026, 9, 2))
        txn("400.00", category("Pay"), date(2026, 9, 3))
        txn("-500.00", category("Rent"), date(2026, 10, 2))
        txn("1000.00", category("Pay"), date(2026, 10, 3))
        text = summaries.template_text(summaries.numbers(alice, OCTOBER, FIRST))
        assert (
            "- Income $1,000.00: you kept $500.00, 50.0% of it (in September you spent more than "
            "came in)."
        ) in text


class TestTemplate:
    def test_the_template_text(self, spending):
        text = summaries.template_text(summaries.numbers(spending, OCTOBER, FIRST))
        assert text.startswith(
            "**You spent $342.00 in October**, $42.00 more than September ($300.00). That's "
            "$42.00 more than your 2-month average ($300.00)."
        )
        assert "**What changed**" in text and "**What went well**" in text
        assert "- Income $2,000.00: you kept $1,658.00, 82.9% of it." in text
        assert "- Dining: $180.00, up $80.00 on September ($100.00)." in text
        assert "- Spending down in Groceries." in text
        assert "- No-spend days: 29 of 31." in text
        assert "**What to watch**\n- Dining rose 80.0% on last month." in text

    def test_empty_sections_say_so(self, alice, category, txn, older):
        txn("-20.00", category("Dining"), date(2026, 10, 21))
        text = summaries.template_text(summaries.numbers(alice, OCTOBER, FIRST))
        assert "**What to watch**\n- Nothing to watch right now." in text


class TestAI:
    def test_ai_off_uses_the_template_without_a_call(self, spending, fake_llm):
        written = summaries.generate(spending, FIRST, budget())
        assert {s.written_by for s in written} == {WrittenBy.TEMPLATE}
        assert fake_llm.calls == []

    def test_ai_prose_that_quotes_the_numbers(self, ai_user, spending, fake_llm):
        handled_through(ai_user, date(2026, 9, 30))
        fake_llm.replies = [
            reply(
                "You spent **$342.00** in October, $42.00 more than September.\n\n"
                "**What changed**\n- Dining rose 80.0%.\n\n**What went well**\n- Groceries "
                "fell.\n\n**What to watch**\n- Dining.\n\nCook at home more next month."
            )
        ]
        (summary,) = summaries.generate(ai_user, FIRST, budget())
        assert summary.written_by == WrittenBy.AI
        (call,) = fake_llm.calls
        request = call[3]
        assert request.messages[0]["content"] == summaries.SYSTEM_PROMPT
        sent = json.loads(request.messages[1]["content"])
        assert sent["spent"] == "$342.00" and "unconverted" not in sent
        assert LLMCallLog.objects.get(user=ai_user).task == "summaries"

    def test_an_unverified_number_falls_back(self, ai_user, spending, fake_llm):
        handled_through(ai_user, date(2026, 9, 30))
        fake_llm.replies = [reply("You spent about $340 in October.")]
        (summary,) = summaries.generate(ai_user, FIRST, budget())
        assert summary.written_by == WrittenBy.TEMPLATE

    def test_one_fallback_ends_the_ais_turn_for_the_run(self, ai_user, spending, fake_llm):
        handled_through(ai_user, date(2026, 8, 31))
        fake_llm.replies = [RateLimited(retry_after=2)]
        written = summaries.generate(ai_user, FIRST, budget())
        assert [s.written_by for s in written] == [WrittenBy.TEMPLATE] * 2
        assert len(fake_llm.calls) == 1 and fake_llm.sleeps == []

    def test_names_never_reach_the_prompt(self, ai_user, spending, fake_llm):
        SinkingFund.objects.create(
            user=ai_user,
            kind=FundKind.GOAL,
            name="Zanzibar trip",
            target_amount="1200.00",
            start_date=date(2026, 7, 1),
            target_date=date(2027, 6, 30),
        )
        handled_through(ai_user, date(2026, 9, 30))
        fake_llm.replies = [reply("You spent $342.00.")]
        summaries.generate(ai_user, FIRST, budget())
        sent = fake_llm.calls[0][3].messages[1]["content"]
        assert "Zanzibar" not in sent and '"behind_by"' in sent


class TestStorage:
    def test_encrypted_audited_and_labelled(self, spending):
        handled_through(spending, date(2026, 9, 30))
        (summary,) = summaries.generate(spending, FIRST, budget())
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT text, numbers FROM insights_checkin WHERE id = %s", [summary.pk.hex]
            )
            text, numbers = cursor.fetchone()
        assert "342.00" not in text and "Dining" not in numbers
        assert AuditEvent.objects.get(object_id=str(summary.pk)).actor_type == "system"
        assert summary.label == "October 2026 summary"
        assert str(summary) == "Monthly summary"

    def test_the_latest_unread_summary_wins_the_dashboard(self, spending):
        weekly = checkins.generate(spending, date(2026, 11, 2), budget())
        assert checkins.latest_unread(spending) == weekly
        written = summaries.generate(spending, FIRST, budget())
        assert checkins.latest_unread(spending) == written[-1]
        # The months written with it as a backfill are history: reading it brings up the week's
        # check-in, then nothing.
        checkins.mark_read(Actor.for_user(spending), written[-1])
        assert len(written) == 3 and checkins.latest_unread(spending) == weekly
        checkins.mark_read(Actor.for_user(spending), weekly)
        assert checkins.latest_unread(spending) is None


class TestCron:
    def test_registered_and_runs_once(self, spending, monkeypatch):
        from apps.core import cron as core_cron

        assert core_cron.jobs()["monthly_summary"] is cron.monthly_summary
        monkeypatch.setattr(checkins, "today_local", lambda: FIRST + timedelta(days=1))
        cron.monthly_summary(spending, TimeBudget(240))
        cron.monthly_summary(spending, TimeBudget(240))
        assert CheckIn.objects.filter(user=spending, kind=CheckInKind.MONTHLY).count() == 3
