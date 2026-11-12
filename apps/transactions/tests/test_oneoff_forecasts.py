"""Forecasts leave one-offs out: the row helpers' exclusion, the runway, terms, scenarios and the
month-end projection, and the shared "Leaving out $X" notice with its `?one_offs=include` switch.

Hand-worked numbers: today is 15 Oct 2026, so the runway, scenarios and the projection's pace
average July to September. Groceries are $50 on the 1st, 8th, 15th and 29th of each month ($200 a
month). One-offs: a $1,500 laptop on 20 August (30x the usual $50, uncategorized) and the Montreal
trip (10 to 14 September): a $600 hotel and a $40 dinner. Left out: $2,140. Without them spending
is $200 a month; with them (600 + 2,340 + 840) / 3 = $913.33."""

from datetime import date
from decimal import Decimal

import pytest
from django.test import RequestFactory
from django.urls import reverse

from apps.banking import services as banking
from apps.core.audit import Actor
from apps.insights import charts, trends
from apps.planning import runway, scenarios, terms
from apps.planning import services as planning_services
from apps.planning.models import IncomePeriod, Term
from apps.planning.scenarios import Kind, Lever
from apps.transactions import oneoffs, services
from apps.transactions.models import OneOff
from apps.transactions.oneoffs import LeftOut, OneOffs

from .conftest import category

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 15)
D = Decimal
LEFT_OUT = D("2140.00")


def spend(user, account, merchant, amount, day, cat=None, **fields):
    return services.create_transaction(
        Actor.for_user(user),
        account=account,
        date=day,
        merchant_name=merchant,
        amount=-D(amount),
        category=cat,
        **fields,
    )


@pytest.fixture
def everyday(alice):
    return banking.create_account(
        Actor.for_user(alice),
        user=alice,
        name="Everyday",
        type="chequing",
        opening_balance=D("5000.00"),
        balance_date=date(2026, 10, 10),
    )


@pytest.fixture
def history(alice, everyday):
    groceries, travel = category(alice, "Groceries"), category(alice, "Travel")
    for month in (7, 8, 9):
        for day in (1, 8, 15, 29):
            spend(alice, everyday, "Grocer", "50.00", date(2026, month, day), groceries)
    laptop = spend(alice, everyday, "Laptop Store", "1500.00", date(2026, 8, 20))
    planning_services.create_trip(
        Actor.for_user(alice),
        name="Montreal",
        start_date=date(2026, 9, 10),
        end_date=date(2026, 9, 14),
    )
    hotel = spend(alice, everyday, "Hotel", "600.00", date(2026, 9, 11), travel)
    dinner = spend(alice, everyday, "Bistro", "40.00", date(2026, 9, 12))
    return {"laptop": laptop, "hotel": hotel, "dinner": dinner}


def at_today(monkeypatch):
    monkeypatch.setattr("apps.planning.views.timezone.localdate", lambda: TODAY)
    monkeypatch.setattr("apps.insights.views.timezone.localdate", lambda: TODAY)


# --- The row helpers ---


def test_income_vs_expenses_leaves_out_only_the_ids_it_is_given(alice, history):
    span = charts.month_containing(date(2026, 9, 1))
    actual = charts.income_vs_expenses(alice, span, 3)
    assert actual.expenses == [D("200.00"), D("1700.00"), D("840.00")]
    ids = {history["laptop"].pk, history["hotel"].pk}
    forecast = charts.income_vs_expenses(alice, span, 3, exclude=ids)
    assert forecast.expenses == [D("200.00"), D("200.00"), D("240.00")]


def test_expense_rows_leaves_out_only_the_ids_it_is_given(alice, history):
    first, last = date(2026, 7, 1), date(2026, 9, 30)
    assert len(trends.expense_rows(alice, first, last).rows) == 15
    found = trends.expense_rows(alice, first, last, exclude={history["laptop"].pk})
    assert len(found.rows) == 14
    assert all(row.merchant_name != "Laptop Store" for row in found.rows)


def test_charts_and_actual_totals_are_unchanged(client, alice, history, monkeypatch):
    at_today(monkeypatch)
    client.force_login(alice)
    data = client.get(reverse("chart_income_expenses") + "?month=2026-09").json()
    assert data["expenses"][-3:] == ["200.00", "1700.00", "840.00"]
    rows = trends.month_over_month(alice, charts.month_containing(date(2026, 9, 1)))
    assert rows.this_total == D("840.00")


# --- The forecasts ---


def test_runway_spending_leaves_one_offs_out_and_says_how_much(alice, history):
    result = runway.spending(alice, TODAY, 3)
    assert result.amounts == [D("200.00"), D("200.00"), D("200.00")]
    assert result.average == D("200.00")
    assert result.one_offs.amount == LEFT_OUT and not result.one_offs.include
    assert result.one_offs.description == "Montreal trip, 1 large purchase"


def test_runway_spending_includes_them_when_asked(alice, history):
    result = runway.spending(alice, TODAY, 3, include_one_offs=True)
    assert result.average == D("913.33")
    assert result.one_offs.amount == LEFT_OUT and result.one_offs.include
    assert result.one_offs.excluded == frozenset()


def test_the_amount_counts_only_the_months_averaged(alice, history):
    # Over 12 months only July to September are covered, so the same one-offs.
    assert runway.spending(alice, TODAY, 12).one_offs.amount == LEFT_OUT
    # A one-off from before the window isn't in it.
    spend(alice, history["laptop"].account, "Couch", "900.00", date(2026, 6, 2))
    assert runway.spending(alice, TODAY, 3).one_offs.amount == LEFT_OUT


def test_the_users_never_keeps_a_row_in(alice, history):
    services.set_one_off(Actor.for_user(alice), history["laptop"], OneOff.NO)
    result = runway.spending(alice, TODAY, 3)
    assert result.amounts[1] == D("1700.00")
    assert result.one_offs.amount == D("640.00")
    assert result.one_offs.description == "Montreal trip"


def test_runway_runs_on_the_average_without_one_offs(alice, history):
    left = runway.runway(alice, TODAY)
    counted = runway.runway(alice, TODAY, include_one_offs=True)
    assert left.spending.average == D("200.00") and counted.spending.average == D("913.33")
    assert left.no_income.months > counted.no_income.months


def test_category_stats_leave_out_the_ids_given(alice, history):
    spans = runway.spending(alice, TODAY, 3).spans
    travel = category(alice, "Travel")
    assert scenarios.category_stats(alice, spans)[travel.pk].total == D("600.00")
    stats = scenarios.category_stats(alice, spans, exclude={history["hotel"].pk})
    assert stats[travel.pk].total == D("0.00")


def test_scenarios_average_without_one_offs(alice, history):
    travel = category(alice, "Travel")
    lever = Lever(Kind.CUT, category=travel, percent=D("50"))
    left = scenarios.simulate(alice, [lever], TODAY)
    counted = scenarios.simulate(alice, [lever], TODAY, include_one_offs=True)
    assert left.average_spending == D("200.00") and counted.average_spending == D("913.33")
    assert left.spending.one_offs.amount == LEFT_OUT
    # The cut is of Travel's own average: $0 without the trip's hotel, $200 a month with it.
    assert left.rows[0].actual.spending_after == D("200.00")
    assert counted.rows[0].actual.spending_after == D("813.33")


def test_term_savings_project_at_the_average_without_one_offs(alice, history):
    IncomePeriod.objects.create(
        user=alice,
        label="Job",
        amount=D("100.00"),
        basis="net",
        frequency="monthly",
        start_date=date(2026, 1, 1),
    )
    term = Term.objects.create(
        user=alice, kind="school", name="Winter", start_date="2027-01-04", end_date="2027-04-30"
    )
    term.refresh_from_db()
    (left,) = terms.term_plans(alice, TODAY)
    (counted,) = terms.term_plans(alice, TODAY, include_one_offs=True)
    assert left.savings_at_start > counted.savings_at_start
    assert left.one_offs.amount == LEFT_OUT and counted.one_offs.include


def test_the_projection_pace_leaves_one_offs_out(alice, history):
    month = charts.month_containing(TODAY)
    left = trends.projection(alice, month, TODAY)
    counted = trends.projection(alice, month, TODAY, include_one_offs=True)
    assert left.pace == D("6.52")  # $600 over 92 days
    assert counted.pace == D("29.78")  # $2,740 over 92 days
    assert left.one_offs.amount == LEFT_OUT
    assert left.spent == counted.spent  # spent so far is actual


def test_a_past_month_has_nothing_left_out(alice, history):
    result = trends.projection(alice, charts.month_containing(date(2026, 9, 1)), TODAY)
    assert result.spent == D("840.00") and not result.one_offs


# --- The notice's words and switch ---


def test_parts_name_trips_and_count_the_rest(alice, everyday):
    a = Actor.for_user(alice)
    for i, name in enumerate(["Montreal", "Ski trip"]):
        planning_services.create_trip(
            a, name=name, start_date=date(2026, 9, 1 + 10 * i), end_date=date(2026, 9, 5 + 10 * i)
        )
    spend(alice, everyday, "Hotel", "60.00", date(2026, 9, 2))
    spend(alice, everyday, "Lift", "80.00", date(2026, 9, 12))
    spend(alice, everyday, "Gift", "30.00", date(2026, 9, 25), one_off=OneOff.YES)
    found = OneOffs.for_user(alice, date(2026, 9, 1), date(2026, 9, 30)).left_out()
    assert found.parts == ["Montreal trip", "Ski trip", "1 marked by you"]
    assert found.amount == D("170.00")


def test_more_than_three_trips_are_counted(alice, everyday):
    for i in range(4):
        planning_services.create_trip(
            Actor.for_user(alice),
            name=f"Trip {i}",
            start_date=date(2026, 9, 1 + 7 * i),
            end_date=date(2026, 9, 2 + 7 * i),
        )
        spend(alice, everyday, f"Taxi {i}", "20.00", date(2026, 9, 1 + 7 * i))
    found = OneOffs.for_user(alice, date(2026, 9, 1), date(2026, 9, 30)).left_out()
    assert found.parts == ["4 trips"]


def test_nothing_left_out_is_falsy():
    assert not LeftOut()
    assert LeftOut().excluded == frozenset()


def test_switch_url_flips_the_switch_and_keeps_the_rest():
    factory = RequestFactory()
    request = factory.get("/planning/runway/", {"months": "6"})
    assert oneoffs.switch_url(request) == "/planning/runway/?months=6&one_offs=include"
    request = factory.get("/planning/runway/", {"months": "6", "one_offs": "include"})
    assert oneoffs.switch_url(request) == "/planning/runway/?months=6"
    assert oneoffs.switch_url(factory.get("/x/", {"one_offs": "include"})) == "/x/"


# --- The pages ---

NOTICE = "Leaving out $2,140.00 of one-off spending (Montreal trip, 1 large purchase)"
INCLUDED = "Including $2,140.00 of one-off spending (Montreal trip, 1 large purchase)"


def test_runway_page_says_what_it_leaves_out_and_can_include_it(
    client, alice, history, monkeypatch
):
    at_today(monkeypatch)
    client.force_login(alice)
    page = client.get(reverse("runway")).content.decode()
    assert f"{NOTICE} from this average." in page
    assert "$200.00 a month on average" in page
    assert 'href="/planning/runway/?one_offs=include">Include it' in page
    page = client.get(reverse("runway") + "?one_offs=include").content.decode()
    assert f"{INCLUDED} in this average." in page
    assert "$913.33 a month on average" in page
    assert 'href="/planning/runway/">Leave it out' in page
    # The months switch keeps the choice.
    assert "/planning/runway/?months=6&amp;one_offs=include" in page


def test_no_notice_without_one_offs(client, alice, everyday, monkeypatch):
    at_today(monkeypatch)
    for month in (7, 8, 9):
        spend(alice, everyday, "Grocer", "50.00", date(2026, month, 1))
        spend(alice, everyday, "Grocer", "50.00", date(2026, month, 29))
    client.force_login(alice)
    for url in (reverse("runway"), reverse("trends"), reverse("home")):
        assert "one-off spending" not in client.get(url).content.decode()


def test_trends_and_dashboard_projection_say_what_the_pace_leaves_out(
    client, alice, history, monkeypatch
):
    at_today(monkeypatch)
    client.force_login(alice)
    for url in (reverse("trends"), reverse("home")):
        page = client.get(url).content.decode()
        assert f"{NOTICE} from the everyday pace." in page
        assert "$6.52 a day" in page
        page = client.get(url + "?one_offs=include").content.decode()
        assert f"{INCLUDED} in the everyday pace." in page
        assert "$29.78 a day" in page
    page = client.get(reverse("trends") + "?one_offs=include").content.decode()
    assert "/insights/api/projection/?month=2026-10&amp;one_offs=include" in page


def test_projection_api_follows_the_switch(client, alice, history, monkeypatch):
    at_today(monkeypatch)
    client.force_login(alice)
    url = reverse("chart_projection") + "?month=2026-10"
    # Nothing spent yet this month: the pace for the 16 days left.
    assert client.get(url).json()["total"] == "104.32"
    assert client.get(url + "&one_offs=include").json()["total"] == "476.48"


def test_scenarios_page_says_what_it_leaves_out(client, alice, history, monkeypatch):
    at_today(monkeypatch)
    client.force_login(alice)
    lever = Lever(Kind.CUT, category=category(alice, "Travel"), percent=D("50"))
    url = scenarios.page_url([lever])
    page = client.get(url).content.decode()
    assert f"{NOTICE} from these averages." in page
    assert "one_offs=include" in page
    page = client.get(url + "&one_offs=include").content.decode()
    assert f"{INCLUDED} in these averages." in page
    assert 'name="one_offs" value="include"' in page


def test_terms_pages_say_what_the_savings_forecast_leaves_out(client, alice, history, monkeypatch):
    at_today(monkeypatch)
    term = Term.objects.create(
        user=alice, kind="school", name="Winter", start_date="2027-01-04", end_date="2027-04-30"
    )
    client.force_login(alice)
    page = client.get(reverse("terms")).content.decode()
    assert f"{NOTICE} from the spending average behind the savings forecast." in page
    page = client.get(term.get_absolute_url() + "?one_offs=include").content.decode()
    assert f"{INCLUDED} in the spending average behind these savings." in page


def test_the_notice_counts_only_request_users_one_offs(client, alice, bob, history, monkeypatch):
    at_today(monkeypatch)
    client.force_login(bob)
    for url in (reverse("runway"), reverse("trends"), reverse("home")):
        assert "one-off spending" not in client.get(url).content.decode()
