"""Savings goals: sinking funds of kind goal, one-off only, on their own Goals page at
/planning/goals/, sharing the funds' maths, a linked account's split, Add/Take out and the
detail page; a "Goals" line in the monthly plan, and off safe to spend today with the funds."""

from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from apps.banking.models import Account, BalanceSnapshot
from apps.budgets import funds, rollover
from apps.budgets.models import Budget, FundKind, SinkingFund
from apps.planning.plan import Planner

pytestmark = pytest.mark.django_db

OCT_15 = date(2026, 10, 15)


def make_goal(user, **fields):
    values = {
        "name": "Car",
        "target_amount": Decimal("10000.00"),
        "start_date": date(2026, 10, 1),
        "target_date": date(2027, 8, 31),
        **fields,
    }
    return SinkingFund.objects.create(user=user, kind=FundKind.GOAL, **values)


def make_fund(user, **fields):
    values = {
        "name": "Japan trip",
        "target_amount": Decimal("1200.00"),
        "start_date": date(2026, 10, 1),
        "target_date": date(2027, 3, 31),
        **fields,
    }
    return SinkingFund.objects.create(user=user, **values)


def test_a_goal_is_one_off(alice):
    goal = SinkingFund(
        user=alice,
        kind=FundKind.GOAL,
        name="Car",
        target_amount=Decimal("100"),
        target_date=date(2027, 1, 1),
        frequency="yearly",
    )
    with pytest.raises(ValidationError) as error:
        goal.full_clean()
    assert "frequency" in error.value.message_dict
    assert SinkingFund(user=alice).kind == FundKind.FUND  # existing rows are funds


def test_goals_share_the_funds_maths_and_states(alice):
    goal = make_goal(alice, starting_amount=Decimal("1000.00"))
    status = funds.Book(alice, OCT_15).status_of(goal)
    assert status.per_month == Decimal("818.19")  # 9,000 over Oct to Aug
    assert status.state == "on_track"  # $1,000 ahead of the even path ($419.16)
    done = make_goal(alice, name="Done", starting_amount=Decimal("10000.00"))
    assert funds.Book(alice, OCT_15).status_of(done).state_label == "Reached"
    due = funds.Book(alice, date(2027, 9, 1)).status_of(goal)
    assert due.state_label == "Due" and not due.counts


def test_a_shared_account_splits_across_funds_and_goals(alice):
    savings = Account.objects.create(user=alice, name="Savings", type="savings")
    BalanceSnapshot.objects.create(
        user=alice, account=savings, date=date(2026, 10, 1), balance="1500.00", currency="CAD"
    )
    fund = make_fund(alice, account=savings)  # needed in March: first
    goal = make_goal(alice, account=savings)
    book = funds.Book(alice, OCT_15)
    assert book.status_of(fund).saved == Decimal("1200.00")
    assert book.status_of(goal).saved == Decimal("300.00")
    assert book.status_of(goal).shared_with == 1


def test_the_plan_has_a_goals_line_of_its_own(alice):
    make_fund(alice)
    make_goal(alice, starting_amount=Decimal("1000.00"))
    october = Planner(alice, today=OCT_15).month(OCT_15)
    assert [line.amount for line in october.funds] == [Decimal("200.00")]
    assert [line.amount for line in october.goals] == [Decimal("818.19")]
    assert october.total_goals == Decimal("818.19")
    assert october.left_over == Decimal("-1018.19")


def test_the_plan_takes_an_unsaved_goal_as_a_change(alice):
    goal = SinkingFund(
        user=alice,
        kind=FundKind.GOAL,
        name="Car",
        target_amount=Decimal("1100.00"),
        start_date=date(2026, 10, 1),
        target_date=date(2027, 8, 31),
    )
    october = Planner(alice, [goal], today=OCT_15).month(OCT_15)
    assert october.total_goals == Decimal("100.00")
    assert not SinkingFund.objects.exists()


def test_safe_to_spend_takes_off_what_goals_still_need(alice, dining):
    Budget.objects.create(
        user=alice, category=dining, amount="3100.00", period="monthly", start_date=date(2026, 1, 1)
    )
    make_goal(alice, target_amount=Decimal("1100.00"))  # $100 a month
    today = rollover.today_for(alice, OCT_15)
    assert today.funds_this_month == Decimal("100.00")
    assert today.funds_per_day == Decimal("5.89")  # 100 / 17 days, rounded up
    assert today.total_per_day == Decimal("176.46")  # 3,100 / 17 rounded down, less that


def test_the_goals_page_lists_goals_only(client, alice, bob):
    make_goal(alice, name="Car fund")
    make_fund(alice, name="Japan trip")
    make_goal(bob, name="Bob's boat")
    client.force_login(alice)
    page = client.get(reverse("goal_list")).content.decode()
    assert "Car fund" in page and "Japan trip" not in page and "boat" not in page
    assert "<h1>Goals</h1>" in page and 'aria-current="page"' in page
    funds_page = client.get(reverse("fund_list")).content.decode()
    assert "Japan trip" in funds_page and "Car fund" not in funds_page


def test_a_goal_lives_at_goal_urls_only(client, alice):
    goal = make_goal(alice)
    fund = make_fund(alice)
    client.force_login(alice)
    assert goal.get_absolute_url() == f"/planning/goals/{goal.pk}/"
    assert client.get(goal.get_absolute_url()).status_code == 200
    assert client.get(reverse("fund_detail", args=[goal.pk])).status_code == 404
    assert client.get(reverse("goal_detail", args=[fund.pk])).status_code == 404
    page = client.get(goal.get_absolute_url()).content.decode()
    assert "All goals" in page and "a savings goal" in page and "Add to goal" in page
    assert goal.update_url in page and goal.archive_url in page


def test_create_edit_and_adjust_a_goal(client, alice, bob):
    savings = Account.objects.create(user=alice, name="Savings", type="savings")
    bobs = Account.objects.create(user=bob, name="Bob's", type="savings")
    client.force_login(alice)
    page = client.get(reverse("goal_create")).content.decode()
    assert "Add a savings goal" in page and 'name="frequency"' not in page
    data = {
        "name": "Car",
        "target_amount": "10000",
        "target_date": "2027-08-31",
        "start_date": "2026-10-01",
        "starting_amount": "0",
    }
    response = client.post(reverse("goal_create"), {**data, "account": str(bobs.pk)})
    assert response.status_code == 200 and not SinkingFund.objects.exists()
    response = client.post(reverse("goal_create"), {**data, "frequency": "yearly"})
    goal = SinkingFund.objects.get()
    assert response.url == goal.get_absolute_url()
    assert (goal.kind, goal.frequency, goal.user) == (FundKind.GOAL, "once", alice)
    client.post(goal.update_url, {**data, "target_amount": "12000"})
    goal.refresh_from_db()
    assert (goal.target_amount, goal.kind) == (Decimal("12000.00"), FundKind.GOAL)
    response = client.post(goal.add_url, {"amount": "50", "date": "2026-10-02"})
    assert response.url == goal.get_absolute_url() and goal.adjustments.count() == 1
    client.post(goal.update_url, {**data, "account": str(savings.pk)})
    goal.refresh_from_db()
    assert goal.account == savings
    response = client.post(goal.archive_url)
    assert response.url == reverse("goal_list")
    response = client.post(goal.delete_url)
    assert response.url == reverse("goal_list") and not SinkingFund.objects.exists()


def test_plan_page_shows_the_goals_line(client, alice):
    make_goal(alice, name="Car fund")
    client.force_login(alice)
    page = client.get(reverse("plan")).content.decode()
    assert "<h3>Goals</h3>" in page and "Car fund" in page
