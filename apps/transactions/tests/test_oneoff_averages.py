"""Averages leave one-offs out: the check-in's 12-week and the summary's 3-month averages,
tighten's usual week, the projection card's note, and what the AI gets (the profile and the tools
that return averages, each with `include_one_offs`), never a trip's name.

Same hand-worked history as conftest.py's `history`: groceries are $50 on the 1st, 8th, 15th
and 29th of July to September ($200 a month). One-offs: a $1,500 laptop on 20 August
(uncategorized) and the Montreal trip (10 to 14 September): a $600 hotel (Travel) and a $40
dinner (uncategorized). $2,140 in all."""

import json
from datetime import date
from decimal import Decimal

import pytest
from django.template.loader import render_to_string

from apps.ai import chat, prompt_data
from apps.ai.schema import validate
from apps.budgets import tighten
from apps.budgets.models import Budget
from apps.budgets.periods import Period, Span
from apps.core.audit import Actor
from apps.insights import cards, checkins, summaries, trends
from apps.planning import services as planning_services

from .conftest import category, spend

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 15)
D = Decimal
BOTH = "1 trip, 1 large purchase"


def tool_schema(name):
    tools = chat.READ_TOOLS + chat.TERM_TOOLS
    return tools[[t["name"] for t in tools].index(name)]["parameters"]


# --- Check-ins ---


def test_the_checkin_average_leaves_one_offs_out_and_this_week_stays_actual(
    alice, everyday, history
):
    # A $900 TV this week is a one-off too, but this week's spending is the actual.
    spend(alice, everyday, "TV Store", "900.00", date(2026, 9, 30))
    week = Span.containing(Period.WEEKLY, date(2026, 9, 28))
    data = checkins.numbers(alice, week, date(2026, 10, 5))
    # 12 weeks from 6 July: ten $50 groceries (8 Jul to 15 Sep) = $500, the one-offs left out.
    assert data["weeks_averaged"] == 12
    assert data["spent"] == "950.00"
    assert data["average_week"] == "41.67"
    assert data["average_leaves_out_one_offs"] == {"amount": "2140.00", "made_up_of": BOTH}
    # The pace (July to September) leaves those and the TV out.
    assert data["projection"]["pace_leaves_out_one_offs"] == "3040.00"
    text = checkins.template_text(data)
    assert "Your average week leaves out $2,140.00 of one-off spending (" + BOTH + ")." in text
    numbers = render_to_string("insights/partials/checkin_numbers.html", {"data": data})
    assert "leaving out $3,040.00 of one-off spending" in numbers
    sent = json.dumps(prompt_data.checkin(data))
    assert "2140.00" in sent and "montreal" not in sent.casefold()
    assert "montreal" not in json.dumps(data).casefold()


def test_a_checkin_without_one_offs_has_no_note(alice, everyday):
    groceries = category(alice, "Groceries")
    for day in (1, 8, 15, 22, 29):
        spend(alice, everyday, "Grocer", "50.00", date(2026, 9, day), groceries)
    data = checkins.numbers(alice, Span.containing(Period.WEEKLY, date(2026, 9, 28)), TODAY)
    assert "average_leaves_out_one_offs" not in data
    assert "one-off" not in checkins.template_text(data)


# --- Monthly summaries ---


def test_the_summary_average_leaves_one_offs_out_and_months_stay_actual(alice, history):
    month = Span.containing(Period.MONTHLY, date(2026, 9, 1))
    data = summaries.numbers(alice, month, date(2026, 10, 1))
    assert data["spent"] == "840.00"  # 200 + the trip's 640
    assert data["last_month"]["spent"] == "1700.00"  # the laptop counts in August's actual
    # July and August (the first transaction is in July) without the laptop: $200 a month.
    assert data["months_averaged"] == 2
    assert data["average_month"] == "200.00"
    assert data["average_leaves_out_one_offs"] == {
        "amount": "1500.00",
        "made_up_of": "1 large purchase",
    }
    text = summaries.template_text(data)
    assert (
        "That's $640.00 more than your 2-month average ($200.00). That average leaves out "
        "$1,500.00 of one-off spending (1 large purchase)." in text
    )
    assert "1500.00" in json.dumps(prompt_data.monthly_summary(data))


# --- Tighten ---


def test_the_usual_week_leaves_one_offs_out_unless_included(alice, history):
    # The 8 weeks before Monday 12 October start on 17 August: groceries on 29 Aug and 1, 8,
    # 15 and 29 Sep ($250); the hotel is the only one-off in a category with a cap.
    result = tighten.week(alice, TODAY)
    assert [(c.category.name, c.usual) for c in result.caps] == [("Groceries", D("31.25"))]
    assert result.one_offs.amount == D("600.00")
    assert result.one_offs.unnamed == "1 trip"
    included = tighten.week(alice, TODAY, include_one_offs=True)
    assert {c.category.name: c.usual for c in included.caps} == {
        "Travel": D("75.00"),
        "Groceries": D("31.25"),
    }
    assert included.one_offs.include and included.one_offs.amount == D("600.00")


# --- The projection card ---


def test_the_projection_card_notes_what_its_pace_leaves_out(alice, history):
    Budget.objects.create(
        user=alice,
        category=category(alice, "Groceries"),
        amount="10.00",
        period="monthly",
        start_date="2026-01-01",
    )
    [card] = cards.projection_cards(alice, TODAY)
    assert card.text.endswith(" The pace leaves out $2,140.00 of one-off spending.")
    assert card.figures["pace_leaves_out_one_offs"] == "2140.00"
    included = trends.projection(
        alice, Span.containing(Period.MONTHLY, TODAY), TODAY, include_one_offs=True
    )
    [card] = cards.projection_cards(alice, TODAY, included)
    assert "one-off" not in card.text and "pace_leaves_out_one_offs" not in card.figures


# --- The AI ---


def test_income_expenses_months_are_actual_and_averages_leave_one_offs_out(alice, history):
    span = Span.containing(Period.MONTHLY, date(2026, 9, 1))
    data = prompt_data.income_expenses(alice, span, 3)
    assert [m["expenses_cad"] for m in data["months"]] == ["200.00", "1700.00", "840.00"]
    assert list(data)[1:5] == [
        "average_income_cad",
        "average_expenses_cad",
        "average_net_cad",
        "one_off_spending_left_out_of_averages",
    ]
    assert data["average_expenses_cad"] == "200.00"
    assert data["average_net_cad"] == "-200.00"
    assert data["one_off_spending_left_out_of_averages"] == {
        "amount_cad": "2140.00",
        "made_up_of": BOTH,
    }
    included = prompt_data.income_expenses(alice, span, 3, include_one_offs=True)
    assert included["average_expenses_cad"] == "913.33"
    assert included["one_off_spending_counted_in_averages"]["amount_cad"] == "2140.00"
    assert "one_off_spending_left_out_of_averages" not in included


def test_the_profile_averages_leave_one_offs_out_without_the_trip_name(alice, history):
    profile = prompt_data.financial_profile(alice, TODAY)
    months = profile["last_3_full_months"]
    assert months["average_expenses_cad"] == "200.00"
    assert months["one_off_spending_left_out_of_averages"] == {
        "amount_cad": "2140.00",
        "made_up_of": BOTH,
    }
    assert "montreal" not in json.dumps(profile).casefold()


def test_a_trip_changes_the_profile_fingerprint(alice, history):
    before = chat._fingerprint(alice, TODAY)
    trip = planning_services.create_trip(
        Actor.for_user(alice),
        name="Ottawa",
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 3),
    )
    added = chat._fingerprint(alice, TODAY)
    assert added != before
    planning_services.update_trip(Actor.for_user(alice), trip, end_date=date(2026, 7, 4))
    assert chat._fingerprint(alice, TODAY) != added


@pytest.mark.parametrize(
    "name, arguments",
    [
        ("get_income_expenses", {"months": 3, "end_month": "2026-09"}),
        ("get_week_tightening", {}),
        ("get_runway", {}),
        (
            "get_scenario",
            {"changes": [{"type": "cut_category", "category": "Groceries", "percent": 10}]},
        ),
    ],
)
def test_average_tools_leave_one_offs_out_unless_asked(alice, history, name, arguments):
    validate(tool_schema(name), {**arguments, "include_one_offs": True})
    data, _label = chat.run_tool(alice, name, arguments, TODAY)
    text = json.dumps(data)
    assert '"one_off_spending_left_out_of_averages"' in text
    assert '"made_up_of"' in text and "montreal" not in text.casefold()
    data, label = chat.run_tool(alice, name, {**arguments, "include_one_offs": True}, TODAY)
    assert '"one_off_spending_counted_in_averages"' in json.dumps(data)
    with pytest.raises(chat.ToolInputError, match="include_one_offs"):
        chat.run_tool(alice, name, {**arguments, "include_one_offs": "yes"}, TODAY)


def test_the_runway_tool_averages_without_one_offs(alice, history):
    data, _label = chat.run_tool(alice, "get_runway", {}, TODAY)
    assert data["average_monthly_spending_cad"] == "200.00"
    assert data["one_off_spending_left_out_of_averages"]["amount_cad"] == "2140.00"
    data, _label = chat.run_tool(alice, "get_runway", {"include_one_offs": True}, TODAY)
    assert data["average_monthly_spending_cad"] == "913.33"


def test_the_scenario_link_keeps_the_include_switch(alice, history):
    arguments = {
        "changes": [{"type": "cut_category", "category": "Groceries", "percent": 10}],
        "include_one_offs": True,
    }
    data, label = chat.run_tool(alice, "get_scenario", arguments, TODAY)
    assert data["vs_recent_spending"]["average_monthly_spending_now_cad"] == "913.33"
    assert label["url"].endswith("&one_offs=include")
    _data, label = chat.run_tool(
        alice, "get_scenario", {**arguments, "include_one_offs": False}, TODAY
    )
    assert "one_offs" not in label["url"]


def test_the_terms_tool_takes_include_one_offs(alice, history):
    from apps.planning.models import Term
    from apps.users.services import set_term_mode

    set_term_mode(Actor.for_user(alice), True, user=alice)
    Term.objects.create(
        user=alice,
        kind="school",
        name="Fall at Larkspur U",
        start_date=date(2026, 11, 2),  # savings projected forward at the runway's average
        end_date=date(2026, 12, 18),
    )
    validate(tool_schema("get_terms"), {"include_one_offs": True})
    data, _label = chat.run_tool(alice, "get_terms", {}, TODAY)
    left_out = data["school_term"].get("one_off_spending_left_out_of_averages")
    assert left_out == {"amount_cad": "2140.00", "made_up_of": BOTH}
    data, _label = chat.run_tool(alice, "get_terms", {"include_one_offs": True}, TODAY)
    assert "one_off_spending_counted_in_averages" in data["school_term"]
