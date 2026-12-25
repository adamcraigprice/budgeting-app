"""The scenario simulator. Hand-worked numbers: today is 15 Oct 2026, so a 6-month scenario runs
November 2026 to April 2027. Recent spending (July to September) is $100 a month on dining (four
$25 meals each month) and $300 on groceries: $400 a month (the groceries marked never one-off,
since $300 is over 3x the usual $25 purchase). Take-home pay is $2,000 on the 1st,
so savings against recent spending are $1,600 a month; the plan (income, nothing budgeted) leaves
$2,000 a month."""

from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.banking import services as banking
from apps.budgets.models import Budget
from apps.core.audit import Actor
from apps.planning import scenarios
from apps.planning.forms import ScenarioInput
from apps.planning.models import IncomePeriod, RecurringExpense
from apps.planning.scenarios import Kind, Lever, ScenarioError, simulate
from apps.transactions import services as transactions
from apps.transactions.models import Category, OneOff, Transaction

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 15)
D = Decimal


def category(user, name):
    return Category.objects.get(user=user, name=name)


def spend(user, account, name, amount, day):
    transactions.create_transaction(
        Actor.for_user(user),
        account=account,
        merchant_name="Somewhere",
        amount=D(amount),
        date=day,
        category=category(user, name),
    )


@pytest.fixture
def saver(alice):
    account = banking.create_account(
        Actor.for_user(alice),
        user=alice,
        name="Everyday",
        type="chequing",
        opening_balance=D("5000.00"),
        balance_date=date(2026, 10, 10),
    )
    for month in (7, 8, 9):
        for day in (1, 8, 15, 22):
            spend(alice, account, "Dining", "-25.00", date(2026, month, day))
        spend(alice, account, "Groceries", "-300.00", date(2026, month, 1 if month < 9 else 28))
    Transaction.objects.filter(user=alice, amount=D("-300.00")).update(one_off=OneOff.NO)
    IncomePeriod.objects.create(
        user=alice,
        label="Day job",
        amount=D("2000.00"),
        basis="net",
        frequency="monthly",
        start_date=date(2026, 1, 1),
    )
    return alice


def changes(result, part):
    return [getattr(row, part).change for row in result.rows]


def test_window_is_the_next_full_months():
    spans = scenarios.window(TODAY, 3)
    assert [s.start for s in spans] == [date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)]
    assert len(scenarios.window(TODAY)) == 6


def test_baselines_without_changes_come_from_recent_spending_and_the_plan(saver):
    lever = Lever(Kind.ADD_EXPENSE, amount=D("0.01"), frequency="yearly", start=date(2028, 1, 1))
    result = simulate(saver, [lever], TODAY)
    assert result.months == 6
    assert result.average_spending == D("400.00")
    assert result.averaged_label == "July 2026 to September 2026"
    first = result.rows[0]
    assert (first.actual.income_before, first.actual.spending_before) == (D("2000"), D("400.00"))
    assert first.actual.before == D("1600.00")
    assert first.plan.before == D("2000.00")
    assert result.actual_before == D("9600.00")
    assert result.plan_before == D("12000.00")
    assert result.actual_change == result.plan_change == D("0.00")


def test_habit_uses_the_average_purchase_and_replaces_the_category(saver):
    """Dining 3 times a week at the average $25: $75 a week, $321.43 in November (30 days) and
    $332.14 in December (31 days), in place of the usual $100 a month (actual) or of nothing
    budgeted (plan)."""
    lever = Lever(Kind.HABIT, category=category(saver, "Dining"), times=D("3"))
    result = simulate(saver, [lever], TODAY)
    assert result.described[0].text == (
        "Dining: 3 times a week at $25.00 each (your average Dining purchase)"
    )
    actual, plan = changes(result, "actual"), changes(result, "plan")
    assert actual[:2] == [D("-221.43"), D("-232.14")]
    assert plan[:2] == [D("-321.43"), D("-332.14")]
    assert result.rows[0].actual.spending_after == D("621.43")
    assert result.actual_change == sum(actual)
    assert lever.cost is None  # the default isn't written into the lever (or its link)


def test_habit_with_a_cost_and_no_history_needs_the_cost(alice):
    dining = category(alice, "Dining")
    with pytest.raises(ScenarioError, match="enter a cost each time"):
        simulate(alice, [Lever(Kind.HABIT, category=dining, times=D("2"))], TODAY)
    result = simulate(alice, [Lever(Kind.HABIT, category=dining, times=D(2), cost=D(10))], TODAY)
    assert not result.actual_ready
    assert result.actual_change is None
    assert result.rows[0].actual is None
    assert changes(result, "plan")[0] == D("-85.71")  # $20 a week for 30 days
    assert any("full month of transactions" in note for note in result.notes)


def test_set_a_category_edits_its_budget(saver):
    dining = category(saver, "Dining")
    Budget.objects.create(
        user=saver, category=dining, amount=D("150.00"), period="monthly", start_date=TODAY
    )
    lever = Lever(Kind.SET, category=dining, amount=D("50.00"), per="month")
    result = simulate(saver, [lever], TODAY)
    assert result.rows[0].plan.before == D("1850.00")
    assert changes(result, "plan") == [D("100.00")] * 6
    assert changes(result, "actual") == [D("50.00")] * 6
    assert result.described[0].text == "Dining: $50.00 a month"
    # Nothing is saved.
    assert Budget.objects.get(user=saver, category=dining).amount == D("150.00")


def test_set_a_category_per_week(saver):
    lever = Lever(Kind.SET, category=category(saver, "Dining"), amount=D("70.00"), per="week")
    result = simulate(saver, [lever], TODAY, months=3)
    assert changes(result, "actual") == [D("-200.00"), D("-210.00"), D("-210.00")]


def test_cut_without_a_budget_changes_only_recent_spending(saver):
    lever = Lever(Kind.CUT, category=category(saver, "Dining"), percent=D("50"))
    result = simulate(saver, [lever], TODAY)
    assert changes(result, "actual") == [D("50.00")] * 6
    assert changes(result, "plan") == [D("0.00")] * 6
    assert "has no budget in the monthly plan" in result.notes[0]
    assert result.described[0].text == "Dining: cut by 50%"


def test_cut_with_a_budget_cuts_the_budget(saver):
    groceries = category(saver, "Groceries")
    Budget.objects.create(
        user=saver, category=groceries, amount=D("400.00"), period="monthly", start_date=TODAY
    )
    lever = Lever(Kind.CUT, category=groceries, percent=D("25"))
    result = simulate(saver, [lever], TODAY, months=3)
    assert changes(result, "plan") == [D("100.00")] * 3
    assert changes(result, "actual") == [D("75.00")] * 3


def test_add_a_recurring_expense_and_a_one_off(saver):
    levers = [
        Lever(Kind.ADD_EXPENSE, amount=D("100.00"), frequency="monthly"),
        Lever(Kind.ONE_OFF, amount=D("600.00"), start=date(2027, 1, 10)),
    ]
    result = simulate(saver, levers, TODAY)
    expected = [D("-100.00"), D("-100.00"), D("-700.00"), D("-100.00"), D("-100.00"), D("-100")]
    assert changes(result, "actual") == expected
    assert changes(result, "plan") == expected
    assert result.actual_change == D("-1200.00")
    assert result.described[1].text == "A one-off $600.00 purchase on Jan 10, 2027"


def test_a_one_off_outside_the_window_is_an_error(saver):
    with pytest.raises(ScenarioError, match="from Nov 1, 2026 to Apr 30, 2027"):
        simulate(saver, [Lever(Kind.ONE_OFF, amount=D(5), start=date(2026, 10, 20))], TODAY)


def test_cancel_a_recurring_expense(saver):
    gym = RecurringExpense.objects.create(
        user=saver, label="Gym", amount=D("50.00"), frequency="monthly", start_date=date(2026, 1, 5)
    )
    lever = Lever(Kind.CANCEL_EXPENSE, expense=gym, start=date(2027, 1, 1))
    result = simulate(saver, [lever], TODAY)
    assert result.rows[0].plan.before == D("1950.00")
    assert changes(result, "plan") == [D(0), D(0), D(50), D(50), D(50), D(50)]
    assert changes(result, "actual") == [D(0), D(0), D(50), D(50), D(50), D(50)]
    assert result.described[0].text == "Cancel Gym ($50.00 monthly, from Jan 1, 2027)"
    assert (
        result.described[0].ai_text
        == "Cancel a recurring expense ($50.00 monthly, from Jan 1, 2027)"
    )
    gym.refresh_from_db()
    assert gym.end_date is None


def test_cancelling_what_ends_before_the_scenario_says_why_nothing_changes(client, saver):
    rent = RecurringExpense.objects.create(
        user=saver,
        label="Rent",
        amount=D("780.00"),
        frequency="monthly",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 10, 31),
    )
    result = simulate(saver, [Lever(Kind.CANCEL_EXPENSE, expense=rent)], TODAY)
    assert result.plan_change == 0
    # The AI reads the notes too: no label in them.
    assert result.notes == [
        "The expense you're cancelling has no payments from Nov 1, 2026 to Apr 30, 2027 "
        "(it ends Oct 31, 2026), so cancelling it changes nothing.",
        "Recent spending is an average of past months, so it still counts what you paid for that "
        "expense then.",
    ]
    client.force_login(saver)
    page = client.get(reverse("scenarios")).content.decode()
    assert "Rent ($780.00 monthly, ends Oct 31, 2026)" in page


def test_changing_income_that_has_ended_says_why_nothing_changes(saver):
    job = IncomePeriod.objects.get(user=saver)
    job.end_date = date(2026, 10, 20)
    job.save()
    lever = Lever(Kind.CHANGE_INCOME, income=job, amount=D("10.00"))
    assert simulate(saver, [lever], TODAY).notes == [
        "The income you're changing has no payments from Nov 1, 2026 to Apr 30, 2027, so this "
        "changes nothing."
    ]


def test_page_asks_for_a_change_when_none_is_picked(client, saver):
    client.force_login(saver)
    page = client.get(reverse("scenarios"), {"months": "6", "l0-kind": ""}).content.decode()
    assert "Pick a change first" in page
    assert "Pick a change first" not in client.get(reverse("scenarios")).content.decode()


def test_add_income(saver):
    lever = Lever(Kind.ADD_INCOME, amount=D("500.00"), frequency="monthly", basis="net")
    result = simulate(saver, [lever], TODAY, months=3)
    assert changes(result, "actual") == [D("500.00")] * 3
    assert changes(result, "plan") == [D("500.00")] * 3


def test_gross_income_counts_after_estimated_deductions(saver):
    lever = Lever(Kind.ADD_INCOME, amount=D("1000.00"), frequency="monthly", basis="gross")
    result = simulate(saver, [lever], TODAY, months=3)
    for change in changes(result, "actual"):
        assert D("0") < change < D("1000.00")


def test_a_gap_in_all_income_then_it_resumes(saver):
    lever = Lever(Kind.CHANGE_INCOME, start=date(2027, 1, 1), end=date(2027, 2, 28))
    result = simulate(saver, [lever], TODAY)
    expected = [D(0), D(0), D(-2000), D(-2000), D(0), D(0)]
    assert changes(result, "actual") == expected
    assert changes(result, "plan") == expected
    assert result.described[0].text == "All income stopped from Jan 1, 2027 until Feb 28, 2027"


def test_a_raise_on_one_income_period(saver):
    job = IncomePeriod.objects.get(user=saver)
    lever = Lever(Kind.CHANGE_INCOME, income=job, amount=D("2500.00"), start=date(2027, 3, 1))
    result = simulate(saver, [lever], TODAY)
    assert changes(result, "plan") == [D(0)] * 4 + [D(500)] * 2
    assert result.described[0].text == "Day job: paid $2,500.00 each payment from Mar 1, 2027"
    assert result.described[0].ai_text == (
        "One income period paid $2,500.00 each payment from Mar 1, 2027"
    )


def test_changing_income_with_none_is_an_error(alice):
    with pytest.raises(ScenarioError, match="no income"):
        simulate(alice, [Lever(Kind.CHANGE_INCOME)], TODAY)


def test_two_changes_to_one_category_and_too_many(saver):
    dining = category(saver, "Dining")
    with pytest.raises(ScenarioError, match="two changes"):
        simulate(
            saver,
            [
                Lever(Kind.CUT, category=dining, percent=D(10)),
                Lever(Kind.SET, category=dining, amount=D(1)),
            ],
            TODAY,
        )
    with pytest.raises(ScenarioError, match="at most 8"):
        simulate(saver, [Lever(Kind.ADD_INCOME, amount=D(1))] * 9, TODAY)
    with pytest.raises(ScenarioError, match="at least one"):
        simulate(saver, [], TODAY)


def test_an_unknown_horizon_falls_back_to_six(saver):
    lever = Lever(Kind.ADD_INCOME, amount=D(1))
    assert simulate(saver, [lever], TODAY, months=5).months == 6
    assert len(simulate(saver, [lever], TODAY, months=12).rows) == 12


# --- The query string and the page ---


def test_query_round_trips_through_the_form(saver):
    dining = category(saver, "Dining")
    job = IncomePeriod.objects.get(user=saver)
    levers = [
        Lever(Kind.HABIT, category=dining, times=D("3")),
        Lever(Kind.ADD_EXPENSE, amount=D("12.50"), frequency="weekly", start=date(2026, 12, 1)),
        Lever(Kind.CHANGE_INCOME, start=date(2027, 1, 1), end=date(2027, 1, 31)),
        Lever(Kind.CHANGE_INCOME, income=job, amount=D("2100.00")),
    ]
    from django.http import QueryDict

    entry = ScenarioInput(saver, QueryDict(scenarios.query(levers, 12)))
    assert entry.is_valid(), entry.errors_text()
    assert entry.months == 12
    parsed = entry.levers
    assert [lever.kind for lever in parsed] == [lever.kind for lever in levers]
    assert parsed[0].category == dining and parsed[0].times == D("3") and parsed[0].cost is None
    assert (parsed[1].amount, parsed[1].frequency, parsed[1].start) == (
        D("12.50"),
        "weekly",
        date(2026, 12, 1),
    )
    assert parsed[2].income is None and parsed[2].end == date(2027, 1, 31)
    assert parsed[3].income == job and parsed[3].amount == D("2100.00")
    assert len(entry.forms) == 5  # the four changes and an empty slot


def test_form_needs_each_kinds_fields(saver):
    from django.http import QueryDict

    entry = ScenarioInput(saver, QueryDict("l0-kind=habit&l1-kind=one_off&l1-amount=5"))
    assert not entry.is_valid()
    text = entry.errors_text()
    assert "change 1, category: This change needs a category." in text
    assert "change 1, times: This change needs how many times a week." in text
    assert "change 2, start: This change needs a date." in text


def test_form_refuses_all_income_with_an_amount(saver):
    from django.http import QueryDict

    entry = ScenarioInput(saver, QueryDict("l0-kind=change_income&l0-income=all&l0-amount=5"))
    assert not entry.is_valid()
    assert "can only be stopped" in entry.errors_text()


def test_page_without_a_scenario_shows_the_form(client, saver):
    client.force_login(saver)
    response = client.get(reverse("scenarios"))
    assert response.status_code == 200
    assert response.context["result"] is None
    assert len(response.context["entry"].forms) == 1
    assert b"See the scenario" in response.content


def test_page_shows_both_baselines(client, saver, monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *a: TODAY)
    client.force_login(saver)
    dining = category(saver, "Dining")
    response = client.get(
        reverse("scenarios"),
        {"months": "3", "l0-kind": "habit", "l0-category": dining.pk, "l0-times": "3"},
    )
    assert response.status_code == 200
    result = response.context["result"]
    assert result.months == 3
    assert result.actual_change == D("-685.71")  # 221.43 + 232.14 + 232.14
    html = response.content.decode()
    assert "Dining: 3 times a week at $25.00 each" in html
    assert "−$685.71" in html
    assert "November 2026" in html


def test_page_refuses_another_users_category(client, saver, bob):
    client.force_login(bob)
    dining = category(saver, "Dining")
    response = client.get(
        reverse("scenarios"), {"l0-kind": "set", "l0-category": dining.pk, "l0-amount": "5"}
    )
    assert response.status_code == 200
    assert response.context["result"] is None
    assert "Select a valid choice" in response.content.decode()
    assert "Dining: $5.00" not in response.content.decode()


def test_page_shows_an_error_it_cannot_work_out(client, saver):
    client.force_login(saver)
    response = client.get(
        reverse("scenarios"), {"l0-kind": "one_off", "l0-amount": "5", "l0-start": "2020-01-01"}
    )
    assert "Pick a date for the one-off purchase" in response.content.decode()
