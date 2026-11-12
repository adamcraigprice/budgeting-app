"""The chat's get_scenario tool: the planning.scenarios numbers through the Scenarios page's own
form, sent as category names and amounts only, with the page's link kept off the wire. Same
hand-worked data as apps/planning/tests/test_scenarios.py: today is 15 Oct 2026, recent
spending is $100 a month on dining (four $25 meals) and $300 on groceries, take-home pay is
$2,000 a month."""

import json
from datetime import date
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import pytest
from django.http import QueryDict
from django.urls import reverse

from apps.ai import chat
from apps.ai.providers import RawToolCall
from apps.ai.schema import validate
from apps.banking import services as banking
from apps.banking.models import Account
from apps.core.audit import Actor
from apps.core.timebudget import TimeBudget
from apps.planning.forms import ScenarioInput
from apps.planning.models import IncomePeriod, RecurringExpense
from apps.transactions import services as transactions
from apps.transactions.models import Category, OneOff, Transaction

from .conftest import make_key, make_settings, reply

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 15)
D = Decimal


def schema():
    return chat.TOOLS[[t["name"] for t in chat.TOOLS].index("get_scenario")]["parameters"]


@pytest.fixture
def saver(alice):
    account = banking.create_account(
        Actor.for_user(alice),
        user=alice,
        name="Jordan's chequing",
        type="chequing",
        last4="4567",
        opening_balance=D("5000.00"),
        balance_date=date(2026, 10, 10),
    )
    for month in (7, 8, 9):
        for day in (1, 8, 15, 22):
            transactions.create_transaction(
                Actor.for_user(alice),
                account=account,
                merchant_name="Pizza Nova",
                amount=D("-25.00"),
                date=date(2026, month, day),
                category=Category.objects.get(user=alice, name="Dining"),
            )
        transactions.create_transaction(
            Actor.for_user(alice),
            account=account,
            merchant_name="Loblaws",
            amount=D("-300.00"),
            date=date(2026, month, 1 if month < 9 else 28),
            category=Category.objects.get(user=alice, name="Groceries"),
        )
    # $300 is over 3x the usual $25 purchase: kept in, as the planning tests do.
    Transaction.objects.filter(user=alice, amount=D("-300.00")).update(one_off=OneOff.NO)
    IncomePeriod.objects.create(
        user=alice,
        label="Jordan Quinlan's firm",
        amount=D("2000.00"),
        basis="net",
        frequency="monthly",
        start_date=date(2026, 1, 1),
    )
    return alice


def test_habit_scenario(saver):
    arguments = {"changes": [{"type": "habit", "category": "dining", "times_per_week": 3}]}
    validate(schema(), arguments)
    data, label = chat.run_tool(saver, "get_scenario", arguments, TODAY)
    assert list(data)[:2] == [
        "extra_saved_vs_recent_spending_cad",
        "extra_saved_vs_monthly_plan_cad",
    ]
    # Recent spending: $321.43 + $332.14 + $332.14 + $300.00 + $332.14 + $321.43 of dining
    # in place of $100 a month; the plan budgeted nothing for it.
    assert data["extra_saved_vs_recent_spending_cad"] == "-1339.28"
    assert data["extra_saved_vs_monthly_plan_cad"] == "-1939.28"
    assert (data["months"], data["from_month"], data["to_month"]) == (6, "2026-11", "2027-04")
    assert data["changes"] == [
        "Dining: 3 times a week at $25.00 each (your average Dining purchase)"
    ]
    assert data["vs_recent_spending"] == {
        "saved_now_cad": "9600.00",
        "saved_with_scenario_cad": "8260.72",
        "average_monthly_spending_now_cad": "400.00",
        "months_averaged": ["2026-07", "2026-08", "2026-09"],
    }
    assert data["vs_monthly_plan"] == {
        "left_over_now_cad": "12000.00",
        "left_over_with_scenario_cad": "10060.72",
    }
    assert data["by_month"][0] == {
        "month": "2026-11",
        "extra_saved_vs_recent_spending_cad": "-221.43",
        "extra_saved_vs_monthly_plan_cad": "-321.43",
    }
    sent = json.dumps(data)
    dining = Category.objects.get(user=saver, name="Dining")
    for secret in ("Jordan", "4567", str(dining.pk), "Quinlan", "/planning/"):
        assert secret not in sent
    # The label carries the page's link with the inputs filled in.
    assert label["label"] == "Scenario, 6 months"
    url = urlsplit(label["url"])
    assert url.path == reverse("scenarios")
    query = parse_qs(url.query)
    assert query["l0-kind"] == ["habit"] and query["l0-category"] == [str(dining.pk)]
    assert "l0-cost" not in query  # the page works out the same average
    entry = ScenarioInput(saver, QueryDict(url.query))
    assert entry.is_valid() and entry.levers[0].times == D("3")


def test_every_change_type_through_the_tool(saver):
    netflix = RecurringExpense.objects.create(
        user=saver,
        label="Jordan's TV",
        merchant="Netflix",
        amount="18.99",
        start_date=date(2026, 8, 3),
        is_subscription=True,
    )
    account = Account.objects.get(user=saver)
    for month in (8, 9, 10):
        Transaction.objects.create(
            user=saver,
            account=account,
            date=date(2026, month, 3),
            amount="-18.99",
            merchant_name="Netflix",
            kind="expense",
        )
    arguments = {
        "months": 3,
        "changes": [
            {"type": "set_category", "category": "Groceries", "amount": "$250", "per": "month"},
            {"type": "cut_category", "category": "Dining", "percent": 50},
            {"type": "add_expense", "amount": "1,000.00", "frequency": "yearly"},
            {"type": "one_off", "amount": "600", "date": "2026-12-10"},
            {"type": "cancel_subscription", "merchant": "netflix"},
            {"type": "add_income", "amount": "100", "basis": "net", "start": "2027-01-01"},
            {"type": "pause_income", "start": "2027-01-01", "end": "2027-01-31", "amount": "5"},
        ],
    }
    validate(schema(), arguments)
    data, label = chat.run_tool(saver, "get_scenario", arguments, TODAY)
    assert "error" not in data, data
    assert data["changes"] == [
        "Groceries: $250.00 a month",
        "Dining: cut by 50%",
        "Add a $1,000.00 yearly expense from Nov 1, 2026",
        "A one-off $600.00 purchase on Dec 10, 2026",
        "Cancel a recurring expense ($18.99 monthly, from Nov 1, 2026)",
        "Add $100.00 monthly income (take-home) from Jan 1, 2027",
        "All income stopped from Jan 1, 2027 until Jan 31, 2027",
    ]
    # Nov: +50 groceries +50 dining -1000 yearly +18.99 Netflix; Dec: +50 +50 -600 +18.99;
    # Jan: +50 +50 +18.99 +100 -2000.
    assert [m["extra_saved_vs_recent_spending_cad"] for m in data["by_month"]] == [
        "-881.01",
        "-481.01",
        "-1781.01",
    ]
    assert "Jordan" not in json.dumps(data)
    query = parse_qs(urlsplit(label["url"]).query)
    assert query["l4-expense"] == [str(netflix.pk)]
    assert query["l6-income"] == ["all"] and "l6-amount" not in query
    assert ScenarioInput(saver, QueryDict(urlsplit(label["url"]).query)).is_valid()


def test_bad_arguments_go_back_as_errors(saver):
    with pytest.raises(chat.ToolInputError, match="3, 6 or 12"):
        chat.run_tool(saver, "get_scenario", {"months": 5, "changes": [{"type": "habit"}]}, TODAY)
    with pytest.raises(chat.ToolInputError, match="1 to 8 changes"):
        chat.run_tool(saver, "get_scenario", {"changes": []}, TODAY)
    with pytest.raises(chat.ToolInputError, match='No top-level expense category called "Pub"'):
        chat.run_tool(
            saver, "get_scenario", {"changes": [{"type": "habit", "category": "Pub"}]}, TODAY
        )
    with pytest.raises(chat.ToolInputError) as error:
        chat.run_tool(
            saver, "get_scenario", {"changes": [{"type": "habit", "category": "Dining"}]}, TODAY
        )
    assert "change 1, times_per_week: This change needs how many times a week." in str(error.value)
    with pytest.raises(chat.ToolInputError, match="they have none confirmed"):
        chat.run_tool(
            saver,
            "get_scenario",
            {"changes": [{"type": "cancel_subscription", "merchant": "Netflix"}]},
            TODAY,
        )


def test_a_scenario_that_cant_be_worked_out(alice):
    data, label = chat.run_tool(
        alice,
        "get_scenario",
        {"changes": [{"type": "habit", "category": "Dining", "times_per_week": 2}]},
        TODAY,
    )
    assert "enter a cost each time" in data["error"]
    assert label == "Scenario, 6 months"


def test_without_recent_spending_only_the_plan_compares(alice):
    data, _ = chat.run_tool(
        alice,
        "get_scenario",
        {"months": 3, "changes": [{"type": "add_expense", "amount": "100"}]},
        TODAY,
    )
    assert data["extra_saved_vs_recent_spending_cad"] is None
    assert data["extra_saved_vs_monthly_plan_cad"] == "-300.00"
    assert "error" in data["vs_recent_spending"]
    assert data["by_month"][0]["extra_saved_vs_recent_spending_cad"] is None


def test_a_turn_saves_the_scenario_link_and_the_chat_shows_it(client, saver, fake_llm):
    make_key(saver)
    make_settings(saver, enabled=True)
    arguments = {"changes": [{"type": "habit", "category": "Dining", "times_per_week": 3}]}
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "get_scenario", json.dumps(arguments))]),
        reply("You'd save $1,339.28 less over 6 months."),
    ]
    turn = chat.ask(saver, None, "What if I eat out 3x a week?", TimeBudget(200), today=TODAY)
    used = turn.answer.tools_used
    assert used[0]["label"] == "Scenario, 6 months"
    assert used[0]["url"].startswith(reverse("scenarios") + "?")
    assert turn.answer.unverified_numbers == []
    # The link never reaches the model.
    assert "/planning/" not in json.dumps(fake_llm.calls[1][3].messages)
    client.force_login(saver)
    html = client.get(reverse("ai_chat_conversation", args=[turn.conversation.pk])).content
    html = html.decode()
    assert "Open this scenario" in html
    assert used[0]["url"].replace("&", "&amp;") in html
