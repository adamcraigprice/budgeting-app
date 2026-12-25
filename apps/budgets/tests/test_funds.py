import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.urls import reverse
from django.utils import timezone

from apps.ai import prompt_data
from apps.banking.models import Account, BalanceSnapshot
from apps.budgets import funds, rollover, services
from apps.budgets.models import Budget, FundAdjustment, SinkingFund
from apps.budgets.periods import Period, Span
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.planning.plan import Planner

OCT_15 = date(2026, 10, 15)


def make_fund(user, **fields):
    defaults = {
        "name": "Japan trip",
        "target_amount": Decimal("1200.00"),
        "start_date": date(2026, 10, 1),
        "target_date": date(2027, 3, 31),
    }
    return SinkingFund.objects.create(user=user, **{**defaults, **fields})


def add(fund, amount, day):
    return FundAdjustment.objects.create(
        user=fund.user, fund=fund, date=day, amount=Decimal(amount)
    )


def status(user, fund, today=OCT_15):
    return funds.Book(user, today).status_of(fund)


def balance(account, amount, day=date(2026, 10, 1)):
    return BalanceSnapshot.objects.create(
        user=account.user,
        account=account,
        date=day,
        balance=Decimal(amount),
        currency=account.currency,
    )


# Model


class TestModel:
    def test_name_is_encrypted_at_rest(self, alice):
        fund = make_fund(alice, name="Trip to Kyoto")
        with connection.cursor() as cursor:
            cursor.execute("SELECT name FROM budgets_sinkingfund WHERE id = %s", [fund.pk.hex])
            assert "Kyoto" not in cursor.fetchone()[0]

    def test_date_before_start(self, alice):
        fund = SinkingFund(
            user=alice,
            name="X",
            target_amount=Decimal("1"),
            start_date=date(2026, 10, 1),
            target_date=date(2026, 9, 1),
        )
        with pytest.raises(ValidationError) as error:
            fund.full_clean()
        assert "target_date" in error.value.error_dict

    def test_account_must_be_mine_and_not_debt(self, alice, bob):
        card = Account.objects.create(user=alice, name="Visa", type="credit_card")
        bobs = Account.objects.create(user=bob, name="Bob's", type="savings")
        for account in (card, bobs):
            fund = SinkingFund(
                user=alice,
                name="X",
                target_amount=Decimal("1"),
                target_date=date(2027, 1, 1),
                account=account,
            )
            with pytest.raises(ValidationError) as error:
                fund.full_clean()
            assert "account" in error.value.error_dict

    def test_name_rejects_account_numbers(self, alice):
        fund = SinkingFund(
            user=alice, name="Card 4519 0300 1234 5678", target_amount=1, target_date=OCT_15
        )
        with pytest.raises(ValidationError):
            fund.full_clean()


# Dates and cycles


def test_cycles_move_on_by_the_frequency_on_the_original_day(alice):
    fund = make_fund(alice, target_date=date(2027, 1, 31), frequency="monthly")
    assert funds.due_date(fund, 1) == date(2027, 2, 28)
    assert funds.due_date(fund, 2) == date(2027, 3, 31)
    assert funds.cycle_on(fund, date(2027, 1, 31)) == (date(2026, 10, 1), date(2027, 1, 31))
    assert funds.cycle_on(fund, date(2027, 2, 1)) == (date(2027, 2, 1), date(2027, 2, 28))
    assert funds.cycle_on(fund, date(2027, 3, 1)) == (date(2027, 3, 1), date(2027, 3, 31))
    yearly = make_fund(alice, target_date=date(2026, 12, 15), frequency="yearly")
    assert funds.cycle_on(yearly, date(2030, 6, 1)) == (date(2029, 12, 16), date(2030, 12, 15))
    once = make_fund(alice, target_date=date(2026, 12, 15))
    assert funds.cycle_on(once, date(2030, 6, 1)) == (date(2026, 10, 1), date(2026, 12, 15))


def test_periods_left_include_the_current_one():
    assert funds.months_left(OCT_15, date(2027, 3, 31)) == 6
    assert funds.months_left(OCT_15, date(2026, 10, 31)) == 1
    assert funds.weeks_left(OCT_15, date(2027, 3, 31)) == 25
    assert funds.weeks_left(OCT_15, date(2026, 10, 18)) == 1  # Sunday of the same week
    assert funds.months_left(OCT_15, date(2026, 10, 1)) == 0


def test_repeating_manual_fund_carries_a_surplus_but_not_a_shortfall(alice):
    fund = make_fund(
        alice,
        target_amount=Decimal("100.00"),
        start_date=date(2026, 8, 1),
        target_date=date(2026, 8, 31),
        frequency="monthly",
    )
    add(fund, "150.00", date(2026, 8, 5))
    adjustments = list(fund.adjustments.all())
    saved = lambda day: funds.manual_saved(fund, adjustments, day)  # noqa: E731
    assert saved(date(2026, 8, 31)) == Decimal("150.00")  # on its date, before the cost
    assert saved(date(2026, 9, 1)) == Decimal("50.00")  # $50 over carried on
    assert saved(date(2026, 9, 30)) == Decimal("50.00")
    assert saved(date(2026, 10, 1)) == Decimal("0.00")  # $50 short: not carried
    add(fund, "30.00", date(2026, 10, 3))
    adjustments = list(fund.adjustments.all())
    assert saved(date(2026, 10, 3)) == Decimal("30.00")
    assert funds.manual_saved(fund, adjustments, date(2026, 10, 3), include_day=False) == 0


# Status


def test_required_per_month_and_week_and_still_needed_this_month(alice):
    fund = make_fund(alice)
    add(fund, "50.00", date(2026, 10, 10))
    result = status(alice, fund)
    assert result.saved == Decimal("50.00")
    assert (result.months_left, result.weeks_left) == (6, 25)
    # From what the fund held when October began ($0): 1200 / 6.
    assert result.per_month == Decimal("200.00")
    # From what it held when this week began (Monday 12 Oct: $50): 1150 / 25.
    assert result.per_week == Decimal("46.00")
    assert result.this_month == Decimal("150.00")
    assert result.expected == Decimal("92.82")  # 1200 × 14 / 181 days
    assert result.state == funds.State.BEHIND and result.behind_by == Decimal("42.82")
    assert result.progress == 4
    assert result.counts


def test_money_taken_out_raises_what_is_needed_a_month(alice):
    # $3,000 by next August, $1,426.99 of it when December began, then $633.69 comes out.
    today = date(2026, 12, 24)
    account = Account.objects.create(user=alice, name="Savings", type="savings")
    balance(account, "1426.99", date(2026, 11, 30))
    fund = make_fund(
        alice,
        target_amount=Decimal("3000.00"),
        start_date=date(2026, 9, 1),
        target_date=date(2027, 8, 21),
        account=account,
    )
    assert status(alice, fund, today).per_month == Decimal("174.78")
    balance(account, "793.30", date(2026, 12, 20))
    now = status(alice, fund, today)
    assert (now.remaining, now.months_left) == (Decimal("2206.70"), 9)
    assert now.per_month == now.this_month == Decimal("245.19")
    assert now.per_month * now.months_left >= now.remaining
    assert now.per_week * now.weeks_left >= now.remaining
    # January's plan asks for the same.
    january = Span.containing(Period.MONTHLY, date(2027, 1, 1))
    assert now.month_amount(january) == Decimal("245.19")


def test_amounts_round_up_to_the_cent(alice):
    fund = make_fund(alice, target_amount=Decimal("1000.00"), target_date=date(2026, 12, 1))
    assert status(alice, fund).per_month == Decimal("333.34")


def test_starting_amount_counts_as_saved_when_the_month_began(alice):
    fund = make_fund(alice, start_date=OCT_15, starting_amount=Decimal("600.00"))
    result = status(alice, fund)
    assert result.saved == Decimal("600.00")
    # 600 over 17 of October's 31 days and five more months.
    assert result.this_month == result.first_month == Decimal("59.31")
    assert result.per_month == Decimal("108.14")
    assert result.state == funds.State.ON_TRACK  # an even path from today needs $0


# A fund that starts part-way through a month (ISSUE-107)

DEC_24 = date(2026, 12, 24)


def oven(alice, **fields):
    oven = {"name": "New oven", "target_amount": "2400.00", "target_date": date(2027, 6, 30)}
    return make_fund(alice, **{"start_date": DEC_24, **oven, **fields})


def months_from(result, first, count):
    span, amounts = Span.containing(Period.MONTHLY, first), []
    for _ in range(count):
        amounts.append(result.month_amount(span))
        span = span.next()
    return amounts


@pytest.mark.parametrize(
    "today", [date(2026, 11, 30), date(2026, 12, 20), DEC_24, date(2026, 12, 31)]
)
def test_the_first_month_asks_for_a_share_by_its_days_left(alice, today):
    """8 of December's 31 days, then six whole months; the last takes the rounding."""
    result = status(alice, oven(alice), today)
    assert result.first_month == Decimal("98.97")
    assert result.per_month == result.later_per_month == Decimal("383.51")
    assert result.this_month == (Decimal("98.97") if today >= DEC_24 else 0)
    amounts = months_from(result, DEC_24, 8)
    assert amounts == [Decimal("98.97"), *[Decimal("383.51")] * 5, Decimal("383.48"), 0]
    assert sum(amounts) == Decimal("2400.00")


def test_the_share_paid_the_next_month_asks_what_was_said(alice):
    fund = oven(alice)
    add(fund, "98.97", DEC_24)
    january = status(alice, fund, date(2027, 1, 1))
    assert january.first_month is None
    assert january.per_month == january.this_month == Decimal("383.51")


def test_money_put_in_the_first_month_counts_against_its_share(alice):
    """On the first day too; what it started with doesn't."""
    fund = oven(alice, target_amount="3000.00", starting_amount=Decimal("600.00"))
    add(fund, "50.00", DEC_24)
    result = status(alice, fund, date(2026, 12, 28))
    assert (result.first_month, result.this_month) == (Decimal("98.97"), Decimal("48.97"))
    add(fund, "350.00", date(2026, 12, 28))
    more = status(alice, fund, date(2026, 12, 28))
    assert (more.first_month, more.this_month) == (Decimal("98.97"), 0)
    assert more.per_month == Decimal("383.51")  # stays put all month
    assert more.later_per_month == Decimal("333.34")  # 2,000 / 6
    assert sum(months_from(more, date(2027, 1, 1), 6)) == Decimal("2000.00")


def test_money_taken_out_in_the_first_month_raises_its_share(alice):
    fund = oven(alice, starting_amount=Decimal("600.00"))
    add(fund, "-600.00", date(2026, 12, 26))
    assert status(alice, fund, date(2026, 12, 28)).this_month == Decimal("98.97")


def test_a_fund_due_the_month_it_starts_asks_for_all_of_it(alice):
    result = status(alice, oven(alice, target_date=date(2026, 12, 31)), DEC_24)
    assert result.first_month is None
    assert result.per_month == result.this_month == Decimal("2400.00")


def test_a_linked_account_counts_from_its_balance_that_day(alice):
    savings = Account.objects.create(user=alice, name="Savings", type="savings")
    balance(savings, "600.00", DEC_24)
    fund = oven(alice, target_amount="3000.00", account=savings)
    balance(savings, "640.00", date(2026, 12, 28))
    result = status(alice, fund, date(2026, 12, 28))
    assert (result.first_month, result.this_month) == (Decimal("98.97"), Decimal("58.97"))


def test_a_repeating_funds_next_round_has_no_share(alice):
    """Only a fund's own start is part-way: its rounds were already in the plan."""
    fund = make_fund(
        alice, start_date=date(2026, 9, 10), target_date=date(2026, 12, 10), frequency="quarterly"
    )
    result = status(alice, fund, DEC_24)
    assert result.cycle_start == date(2026, 12, 11) and result.first_month is None
    assert result.per_month == Decimal("300.00")  # 1,200 over December to March


@pytest.mark.parametrize(
    "start, today, amounts",
    [
        # per month, still needed this month, each later month, the plan from this month on
        (date(2026, 12, 1), DEC_24, "342.86 292.86 342.86 342.86 342.86"),
        (date(2027, 1, 1), DEC_24, "400.00 0.00 480.00 0.00 400.00"),
        (date(2026, 11, 24), DEC_24, "342.86 292.86 342.86 342.86 342.86"),
        (date(2026, 1, 31), DEC_24, "342.86 292.86 342.86 342.86 342.86"),
    ],
)
def test_a_start_on_the_1st_or_in_an_earlier_month_is_as_it_was(alice, start, today, amounts):
    """To the cent: the amounts are what the app gave before a first month had a share."""
    fund = oven(alice, start_date=start)
    if start < today:
        add(fund, "50.00", date(2026, 12, 20))
    result = status(alice, fund, today)
    plan = months_from(result, today, 2)
    found = [result.per_month, result.this_month, result.later_per_month, *plan]
    assert result.first_month is None
    assert " ".join(str(amount) for amount in found) == amounts


def test_the_pages_and_the_ai_agree_on_a_first_month(client, alice, dining, monkeypatch):
    monkeypatch.setattr(timezone, "localdate", lambda *args: DEC_24)
    Budget.objects.create(
        user=alice, category=dining, amount="310.00", period="monthly", start_date=date(2026, 1, 1)
    )
    fund = oven(alice, kind="goal")
    client.force_login(alice)
    page = client.get(fund.get_absolute_url()).content.decode()
    assert "$383.51" in page and "$98.97 for December, since it starts on Dec 24" in page
    assert "then this for 6 months" in page
    assert "$98.97 for December" in client.get(reverse("goal_list")).content.decode()
    planner = Planner(alice, today=DEC_24)
    assert planner.month(DEC_24).total_goals == Decimal("98.97")
    assert planner.month(date(2027, 1, 1)).total_goals == Decimal("383.51")
    today = rollover.today_for(alice, DEC_24)
    assert today.funds_this_month == Decimal("98.97")
    assert today.funds_per_day == Decimal("12.38")  # over 8 days
    said = prompt_data.goals_and_funds(alice, DEC_24)
    assert said["to_put_by_this_month_cad"] == said["still_needed_this_month_cad"] == "98.97"
    assert (said["items"][0]["first_month_cad"], said["items"][0]["per_month_cad"]) == (
        "98.97",
        "383.51",
    )
    assert (
        "December, so that month asks for $98.97 and each later one for $383.51."
        in (said["items"][0]["line"])
    )


def test_states_reached_due_and_past_its_date(alice):
    fund = make_fund(alice, starting_amount=Decimal("1200.00"))
    assert status(alice, fund).state == funds.State.REACHED
    assert status(alice, fund).this_month == Decimal("0.00")
    short = make_fund(alice, name="Short", target_date=date(2026, 10, 15))
    on_the_day = status(alice, short)
    assert on_the_day.state == funds.State.DUE and on_the_day.counts
    assert on_the_day.this_month == Decimal("1200.00")
    past = status(alice, short, today=date(2026, 10, 16))
    assert past.state == funds.State.DUE and past.overdue and not past.counts
    assert past.this_month == Decimal("0.00")
    later = make_fund(alice, name="Later", start_date=date(2026, 12, 1))
    not_started = status(alice, later)
    assert not_started.state == funds.State.NOT_STARTED
    assert not_started.per_month == Decimal("300.00")  # December to March
    assert not_started.this_month == Decimal("0.00")


def test_archived_funds_count_nowhere(alice):
    fund = make_fund(alice, archived=True)
    book = funds.Book(alice, OCT_15)
    assert not book.active and book.archived[0].fund == fund
    assert book.this_month == Decimal("0.00")
    assert book.month_total(Span.containing(Period.MONTHLY, OCT_15)) == Decimal("0.00")


def test_repeating_fund_restarts_after_its_date(alice):
    fund = make_fund(
        alice,
        target_amount=Decimal("300.00"),
        start_date=date(2026, 9, 1),
        target_date=date(2026, 9, 30),
        frequency="quarterly",
        starting_amount=Decimal("400.00"),
    )
    result = status(alice, fund)
    assert (result.cycle_start, result.due) == (date(2026, 10, 1), date(2026, 12, 30))
    assert result.saved == Decimal("100.00")  # $100 over the first target carried on
    assert result.per_month == Decimal("66.67")  # (300 - 100) / 3
    # Later rounds: the target over the months between dates.
    jan = Span.containing(Period.MONTHLY, date(2027, 1, 1))
    assert result.month_amount(jan) == Decimal("100.00")


def test_linked_account_balance_in_cad_shared_by_date(alice, usd_rates):
    savings = Account.objects.create(user=alice, name="Savings", type="savings")
    balance(savings, "1000.00")
    first = make_fund(
        alice,
        name="B",
        target_amount=Decimal("600.00"),
        account=savings,
        target_date=date(2026, 12, 31),
    )
    second = make_fund(
        alice,
        name="A",
        target_amount=Decimal("800.00"),
        account=savings,
        target_date=date(2027, 1, 31),
    )
    book = funds.Book(alice, OCT_15)
    assert book.status_of(first).saved == Decimal("600.00")  # needed soonest
    assert book.status_of(second).saved == Decimal("400.00")  # the rest
    assert book.status_of(first).shared_with == 1
    # Saving started on Oct 1 with the balance that day: (800 - 400) / 4 months.
    assert book.status_of(second).per_month == Decimal("100.00")
    assert book.status_of(second).this_month == Decimal("100.00")

    usd = Account.objects.create(user=alice, name="US", type="savings", currency="USD")
    balance(usd, "100.00", date(2026, 9, 1))
    usd_rates({OCT_15: "1.4000", date(2026, 9, 30): "1.4000", date(2026, 10, 12): "1.4000"})
    linked = make_fund(alice, name="US fund", account=usd)
    assert status(alice, linked).saved == Decimal("140.00")


def test_linked_account_without_a_balance_counts_zero(alice):
    savings = Account.objects.create(user=alice, name="Savings", type="savings")
    result = status(alice, make_fund(alice, account=savings))
    assert result.unknown and result.saved == Decimal("0.00")
    assert result.per_month == Decimal("200.00")


def test_linked_account_ignores_the_own_tally(alice):
    savings = Account.objects.create(user=alice, name="Savings", type="savings")
    balance(savings, "10.00")
    fund = make_fund(alice, account=savings, starting_amount=Decimal("500.00"))
    add(fund, "70.00", date(2026, 10, 2))
    assert status(alice, fund).saved == Decimal("10.00")


def test_overdrawn_account_counts_zero(alice):
    chequing = Account.objects.create(user=alice, name="Chequing", type="chequing")
    balance(chequing, "-25.00")
    assert status(alice, make_fund(alice, account=chequing)).saved == Decimal("0.00")


# The plan and safe to spend


def test_plan_has_a_sinking_funds_line_that_reduces_left_over(alice):
    make_fund(alice)
    planner = Planner(alice, today=OCT_15)
    october = planner.month(OCT_15)
    assert [line.amount for line in october.funds] == [Decimal("200.00")]
    assert october.total_funds == Decimal("200.00")
    assert october.left_over == Decimal("-200.00")
    assert planner.month(date(2027, 3, 1)).total_funds == Decimal("200.00")
    assert planner.month(date(2027, 4, 1)).funds == []  # after its date
    assert planner.month(date(2026, 9, 1)).funds == []  # before this month
    flow = planner.cash_flow(OCT_15, 7)
    assert flow[-1].running_total == Decimal("-1200.00")


def test_safe_to_spend_takes_off_what_funds_still_need(alice, dining, spend):
    Budget.objects.create(
        user=alice, category=dining, amount="310.00", period="monthly", start_date=date(2026, 1, 1)
    )
    today = rollover.today_for(alice, OCT_15)
    assert today.total_per_day == Decimal("18.23")
    make_fund(alice)
    today = rollover.today_for(alice, OCT_15)
    assert today.budgets_per_day == Decimal("18.23")  # 310 / 17 days, rounded down
    assert today.funds_this_month == Decimal("200.00")
    assert today.funds_per_day == Decimal("11.77")  # 200 / 17 days, rounded up
    assert today.total_per_day == Decimal("6.46")
    make_fund(alice, name="Big", target_amount=Decimal("50000.00"))
    assert rollover.today_for(alice, OCT_15).total_per_day == Decimal("0.00")


# Services


def test_fund_writes_are_audited_without_the_name(alice):
    actor = Actor.for_user(alice)
    fund = services.create_fund(
        actor, name="Kyoto", target_amount=Decimal("100"), target_date=date(2027, 1, 1)
    )
    services.update_fund(actor, fund, target_date=date(2027, 2, 1))
    services.set_fund_archived(actor, fund, True)
    events = AuditEvent.objects.filter(object_type="budgets.sinkingfund").order_by("created_at")
    assert [e.action for e in events] == ["create", "update", "update"]
    assert "Kyoto" not in json.dumps([e.changes for e in events])
    assert events[1].changes == {"target_date": {"old": "2027-01-01", "new": "2027-02-01"}}


def test_add_and_take_out(alice):
    actor = Actor.for_user(alice)
    today = timezone.localdate()
    fund = make_fund(
        alice, start_date=today - timedelta(days=5), target_date=today + timedelta(days=90)
    )
    services.adjust_fund(actor, fund, Decimal("80.00"))
    services.adjust_fund(actor, fund, Decimal("-30.00"), today - timedelta(days=1))
    assert [a.amount for a in fund.adjustments.order_by("created_at")] == [
        Decimal("80.00"),
        Decimal("-30.00"),
    ]
    assert AuditEvent.objects.filter(object_type="budgets.fundadjustment").count() == 2
    with pytest.raises(ValidationError, match="only holds"):
        services.adjust_fund(actor, fund, Decimal("-60.00"))
    with pytest.raises(ValidationError):
        services.adjust_fund(actor, fund, Decimal("1"), today + timedelta(days=1))
    with pytest.raises(ValidationError):
        services.adjust_fund(actor, fund, Decimal("1"), today - timedelta(days=6))


def test_cannot_adjust_a_linked_fund(alice):
    savings = Account.objects.create(user=alice, name="Savings", type="savings")
    fund = make_fund(alice, account=savings, start_date=timezone.localdate())
    with pytest.raises(ValidationError, match="linked account"):
        services.adjust_fund(Actor.for_user(alice), fund, Decimal("5"))


def test_another_user_cannot_write_a_fund(alice, bob):
    fund = make_fund(alice, start_date=timezone.localdate())
    bob_actor = Actor.for_user(bob)
    with pytest.raises(PermissionDenied):
        services.update_fund(bob_actor, fund, name="Mine")
    with pytest.raises(PermissionDenied):
        services.adjust_fund(bob_actor, fund, Decimal("5"))
    with pytest.raises(PermissionDenied):
        services.delete_fund(bob_actor, fund)
    assert not FundAdjustment.objects.exists()


def test_delete_removes_adjustments(alice):
    fund = make_fund(alice, start_date=timezone.localdate())
    services.adjust_fund(Actor.for_user(alice), fund, Decimal("5"))
    services.delete_fund(Actor.for_user(alice), fund)
    assert not SinkingFund.objects.exists() and not FundAdjustment.objects.exists()


# Views


@pytest.fixture
def live_fund(alice):
    today = timezone.localdate()
    return make_fund(alice, start_date=today, target_date=today + timedelta(days=120))


def test_list_shows_only_my_funds(client, alice, bob, live_fund):
    make_fund(bob, name="Bob's boat")
    client.force_login(alice)
    page = client.get(reverse("fund_list")).content.decode()
    assert "Japan trip" in page and "Bob's boat" not in page
    assert "To put by this month" in page and "<meter" in page


def test_list_empty(client, alice):
    client.force_login(alice)
    assert "No sinking funds yet" in client.get(reverse("fund_list")).content.decode()


def test_create_and_edit(client, alice, bob):
    savings = Account.objects.create(user=alice, name="Savings", type="savings")
    bobs = Account.objects.create(user=bob, name="Bob's", type="savings")
    Account.objects.create(user=alice, name="Visa", type="credit_card")
    client.force_login(alice)
    page = client.get(reverse("fund_create")).content.decode()
    assert "Savings" in page and "Visa" not in page and "Bob&#x27;s" not in page
    data = {
        "name": "Laptop",
        "target_amount": "2000",
        "target_date": "2027-06-30",
        "frequency": "once",
        "start_date": "2026-10-01",
        "account": str(savings.pk),
        "starting_amount": "0",
    }
    response = client.post(reverse("fund_create"), {**data, "account": str(bobs.pk)})
    assert response.status_code == 200 and not SinkingFund.objects.exists()
    response = client.post(reverse("fund_create"), data)
    fund = SinkingFund.objects.get()
    assert response.status_code == 302 and response.url == fund.get_absolute_url()
    assert fund.account == savings and fund.user == alice
    response = client.post(
        reverse("fund_update", args=[fund.pk]), {**data, "target_date": "2027-08-31"}
    )
    fund.refresh_from_db()
    assert fund.target_date == date(2027, 8, 31)


def test_detail_and_add_take_out(client, alice, live_fund):
    client.force_login(alice)
    page = client.get(live_fund.get_absolute_url()).content.decode()
    assert "Add to fund" in page and "Per month" in page
    today = timezone.localdate().isoformat()
    response = client.post(
        reverse("fund_add", args=[live_fund.pk]), {"amount": "40", "date": today}
    )
    assert response.status_code == 302
    response = client.post(
        reverse("fund_take_out", args=[live_fund.pk]), {"amount": "50", "date": today}
    )
    assert response.status_code == 200 and "only holds $40.00" in response.content.decode()
    client.post(reverse("fund_take_out", args=[live_fund.pk]), {"amount": "15", "date": today})
    assert sum(a.amount for a in live_fund.adjustments.all()) == Decimal("25.00")
    page = client.get(live_fund.get_absolute_url()).content.decode()
    assert "Taken out" in page and "$25.00 of $1,200.00" in page


def test_another_user_cannot_add_to_my_fund(client, bob, live_fund):
    client.force_login(bob)
    today = timezone.localdate().isoformat()
    response = client.post(reverse("fund_add", args=[live_fund.pk]), {"amount": "5", "date": today})
    assert response.status_code == 404 and not FundAdjustment.objects.exists()


def test_archive_restore_and_delete(client, alice, live_fund):
    client.force_login(alice)
    assert client.get(reverse("fund_archive", args=[live_fund.pk])).status_code == 200
    client.post(reverse("fund_archive", args=[live_fund.pk]))
    live_fund.refresh_from_db()
    assert live_fund.archived
    assert "Archived" in client.get(reverse("fund_list")).content.decode()
    client.post(reverse("fund_archive", args=[live_fund.pk]))
    live_fund.refresh_from_db()
    assert not live_fund.archived
    assert client.get(reverse("fund_delete", args=[live_fund.pk])).status_code == 200
    client.post(reverse("fund_delete", args=[live_fund.pk]))
    assert not SinkingFund.objects.exists()


def test_past_one_off_fund_offers_to_move_or_archive(client, alice):
    fund = make_fund(alice, start_date=date(2026, 1, 1), target_date=date(2026, 2, 1))
    client.force_login(alice)
    page = client.get(reverse("fund_list")).content.decode()
    assert "move its date" in page and "archive it" in page
    assert "or move the date" in client.get(fund.get_absolute_url()).content.decode()


def test_plan_page_shows_the_sinking_funds_line(client, alice, live_fund):
    client.force_login(alice)
    page = client.get(reverse("plan")).content.decode()
    assert "<h3>Sinking funds</h3>" in page and "Japan trip" in page


def test_budgets_page_says_what_funds_take_off(client, alice, dining, live_fund):
    Budget.objects.create(user=alice, category=dining, amount="3100.00", period="monthly")
    client.force_login(alice)
    page = client.get(reverse("budget_list")).content.decode()
    assert "a day for" in page and "sinking funds" in page


def test_linked_balance_growth_this_month_counts_as_added(alice):
    savings = Account.objects.create(user=alice, name="Savings", type="savings")
    balance(savings, "300.00", date(2026, 9, 20))
    balance(savings, "380.00", date(2026, 10, 10))
    fund = make_fund(alice, start_date=date(2026, 9, 1), account=savings)
    result = status(alice, fund)
    assert result.per_month == Decimal("150.00")  # (1200 - 300 on Sep 30) / 6
    assert result.this_month == Decimal("70.00")  # $80 more since


def test_plan_spreads_what_is_left_over_later_months(alice):
    fund = make_fund(alice)
    add(fund, "500.00", date(2026, 10, 10))  # $300 ahead of October's $200
    result = status(alice, fund)
    assert result.this_month == Decimal("0.00")
    planner = Planner(alice, today=OCT_15)
    assert planner.month(OCT_15).total_funds == Decimal("200.00")
    assert result.later_per_month == Decimal("140.00")  # 700 / 5
    assert planner.month(date(2026, 11, 1)).total_funds == Decimal("140.00")
    reached = make_fund(alice, name="Done", starting_amount=Decimal("1200.00"))
    assert (
        status(alice, reached).month_amount(Span.containing(Period.MONTHLY, date(2026, 11, 1))) == 0
    )
