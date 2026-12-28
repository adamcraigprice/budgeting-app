"""The read-only chat: the builders' numbers, the cached profile, a turn with tool rounds, and
the checks on answers. The model is `fake_llm`; nothing reaches a provider."""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.ai import chat, gateway, prompt_data, proposals, providers, refs, scanner, toolsets
from apps.ai.models import ChatMessage, Conversation, FinancialProfile
from apps.ai.providers import RawToolCall
from apps.ai.schema import validate
from apps.ai.templatetags.chat_text import chat_text
from apps.banking import services as banking
from apps.banking.models import BalanceSnapshot, HoldingSnapshot, InvestmentTransaction, Security
from apps.budgets.models import Budget, FundKind, SinkingFund
from apps.budgets.periods import Period, Span
from apps.core.audit import Actor
from apps.core.timebudget import TimeBudget
from apps.planning import recurring, runway
from apps.transactions import services as transactions
from apps.transactions.models import Category

from .conftest import reply

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 24)


def spend(user, account, amount, category, day, merchant="Pizza Nova", **fields):
    return transactions.create_transaction(
        Actor.for_user(user),
        account=account,
        merchant_name=merchant,
        amount=Decimal(amount),
        date=day,
        category=Category.objects.get(user=user, name=category) if category else None,
        **fields,
    )


@pytest.fixture
def money(alice):
    """Alice: a chequing account ($1,500.00), a credit card ($200.00 owed), dining and
    grocery spending and pay this month and last, and a $300 monthly dining budget."""
    actor = Actor.for_user(alice)
    chequing = banking.create_account(
        actor,
        user=alice,
        name="Jordan's chequing",
        type="chequing",
        last4="4567",
        opening_balance=Decimal("1500.00"),
        balance_date=TODAY,
    )
    banking.create_account(
        actor,
        user=alice,
        name="Visa",
        type="credit_card",
        opening_balance=Decimal("200.00"),
        balance_date=TODAY,
    )
    spend(alice, chequing, "-45.67", "Dining", date(2026, 10, 20))
    spend(alice, chequing, "-120.33", "Groceries", date(2026, 10, 21), merchant="Loblaws")
    spend(alice, chequing, "2000.00", "Pay", date(2026, 10, 15), merchant="Payroll")
    spend(alice, chequing, "-30.00", "Dining", date(2026, 9, 10))
    spend(alice, chequing, "1800.00", "Pay", date(2026, 9, 15), merchant="Payroll")
    Budget.objects.create(
        user=alice,
        category=Category.objects.get(user=alice, name="Dining"),
        amount=Decimal("300.00"),
        start_date=date(2026, 1, 1),
    )
    return alice


@pytest.fixture
def older(money):
    """Alice's transactions start in January, with a transfer that counts in no total."""
    chequing = money.account_set.get(type="chequing")
    return spend(money, chequing, "500.00", "Transfer", date(2026, 1, 2))


def month(day=TODAY):
    return Span.containing(Period.MONTHLY, day)


# --- Builders: numbers computed in Python ---


def test_a_budget_is_sent_with_the_amount_the_user_set(money):
    """A $55.00 budget with more than that overspent before was sent as $0.00 (ISSUE-804)."""
    chequing = money.account_set.get(type="chequing")
    spend(money, chequing, "-172.15", "Groceries", date(2026, 10, 14), merchant="Loblaws")
    Budget.objects.create(
        user=money,
        category=Category.objects.get(user=money, name="Groceries"),
        amount=Decimal("55.00"),
        period="weekly",
        start_date=date(2026, 1, 1),
        rollover_mode="carry_forward",
        rollover_since=date(2026, 10, 12),
    )
    wanted = {"period": "monthly", "categories": ["Groceries"]}
    [sent] = chat.run_tool(money, "get_spending", wanted, TODAY)[0]["asked_for"]["budgets"]
    assert (sent["amount_cad"], sent["carried_in_cad"]) == ("55.00", "-117.15")
    week = Span.containing(Period.WEEKLY, TODAY)
    lines = [b["line"] for b in prompt_data.budgets(money, week)["budgets"]]
    assert sent["line"] in lines  # word for word what get_budgets says
    assert sent["line"].endswith("spent of $55.00 (after $117.15 overspend carried in).")
    caps = chat.run_tool(money, "get_week_tightening", {}, TODAY)[0]["categories"]
    [cap] = [c for c in caps if c["category"] == "Groceries"]
    assert (cap["budget_this_week_cad"], cap["carried_in_cad"]) == ("55.00", "-117.15")
    assert cap["over_budget_pace"]  # the overspend still counts: nothing is left to spend


def test_accounts_overview(money):
    data = prompt_data.accounts_overview(money, TODAY)
    assert (data["net_worth_cad"], data["assets_cad"], data["debt_cad"]) == (
        "1300.00",
        "1500.00",
        "200.00",
    )
    chequing, card = (money.account_set.get(type=t) for t in ("chequing", "credit_card"))
    assert data["answer"] == (
        "Net worth: $1,300.00. That's $1,500.00 in accounts less $200.00 owed on "
        f"{refs.stand_in(card)}."
    )
    assert [a["line"] for a in data["accounts"]] == [
        f"{refs.stand_in(chequing)}: Chequing, $1,500.00",
        f"{refs.stand_in(card)}: Credit card, $200.00 owed",
    ]
    assert "Jordan" not in json.dumps(data) and "4567" not in json.dumps(data)


def test_the_accounts_the_user_named(money):
    """ "How much is in my BMO account" was told the app doesn't show bank names."""

    def held(name, amount, **fields):
        fields = {"type": "chequing", "institution_name": "BMO", **fields}
        made = banking.create_account(Actor.for_user(money), name=name, **fields)
        banking.record_balance(Actor.for_user(money), made, TODAY, Decimal(amount))
        return made

    student = held("Student", "2449.36")
    data, _ = chat.run_tool(money, "get_accounts", {"account": "my BMO account"}, TODAY)
    [row] = data["accounts"]
    assert (row["ref"], row["type"], row["balance"]) == (refs.ref(student), "Chequing", "2449.36")
    assert "net_worth_cad" not in data and "held_together_cad" not in data
    held("Rainy day", "50.64", type="savings")
    held("Mastercard", "80.00", type="credit_card")
    data, _ = chat.run_tool(money, "get_accounts", {"account": "BMO"}, TODAY)
    assert (len(data["accounts"]), data["held_together_cad"]) == (3, "2500.00")
    assert "owed_together_cad" not in data
    assert "Rainy" not in json.dumps(data) and "Student" not in json.dumps(data)
    data, _ = chat.run_tool(money, "get_accounts", {"account": "Zenith"}, TODAY)
    assert "ask what the app calls it" in data["error"]


def test_spending_and_budgets(money):
    spending = prompt_data.spending(money, month())
    assert spending["total_cad"] == "166.00"
    assert [(c["category"], c["spent_cad"]) for c in spending["categories"]] == [
        ("Groceries", "120.33"),
        ("Dining", "45.67"),
    ]
    budgets = prompt_data.budgets(money, month())
    [dining] = budgets["budgets"]
    assert dining["line"] == "Dining: $254.33 left. $45.67 spent of $300.00."
    assert budgets["answer"] == "It isn't over."
    assert (dining["amount_cad"], dining["spent_cad"], dining["remaining_cad"]) == (
        "300.00",
        "45.67",
        "254.33",
    )
    spend(money, money.account_set.first(), "-300.00", "Dining", TODAY)
    now = prompt_data.budgets(money, month())
    [dining] = now["budgets"]
    assert dining["line"] == "Dining: over by $45.67. $345.67 spent of $300.00."
    assert (now["answer"], dining["remaining_cad"]) == ("Over budget: Dining by $45.67.", "-45.67")
    assert budgets["spent_outside_budgets_cad"] == "120.33"


def test_spending_adds_up_the_categories_asked_for(money):
    """ "Food" is several categories: one total, worked out in Python, a subcategory with its
    parent counted once, and a name that isn't theirs said."""
    dining = Category.objects.get(user=money, name="Dining")
    coffee = Category.objects.create(user=money, name="Coffee", kind="expense", parent=dining)
    chequing = money.account_set.first()
    transactions.create_transaction(
        Actor.for_user(money),
        account=chequing,
        merchant_name="Bean There",
        amount=Decimal("-4.33"),
        date=TODAY,
        category=coffee,
    )
    data, label = chat.run_tool(
        money,
        "get_spending",
        {"period": "monthly", "categories": ["groceries", "Dining", "Coffee", "Restaurants"]},
        TODAY,
    )
    assert next(iter(data)) == "asked_for" and label == "Spending, October 2026"
    assert "categories" not in data and data["total_cad"] == "170.33"
    asked = data["asked_for"]
    # The history starts on September 10, so no month before is whole enough to compare with.
    assert [b["left_cad"] for b in asked.pop("budgets")] == ["250.00"]
    assert [m["merchant"] for m in asked.pop("top_merchants")][:1] == ["Loblaws"]
    assert len(asked.pop("biggest_purchases")) == 3
    assert asked == {
        "total_cad": "170.33",
        "share_percent": "100.0",
        "each": [
            {"category": "groceries", "spent_cad": "120.33"},
            {"category": "Dining", "spent_cad": "50.00"},
            {"category": "Coffee", "spent_cad": "4.33"},
        ],
        "no_category_called": ["Restaurants"],
    }
    assert "asked_for" not in prompt_data.spending(money, month())


def test_spending_counts_a_refunded_category_in_the_total(money):
    """The month's total is the one every page has, and says what isn't in the categories
    (ISSUE-706)."""
    before = prompt_data.spending(money, month())
    assert "refunded_more_than_spent" not in before
    chequing = money.account_set.get(type="chequing")
    spend(money, chequing, "71.03", "Shopping", date(2026, 10, 20), merchant="Indigo")
    after = prompt_data.spending(money, month())
    assert Decimal(after["total_cad"]) == Decimal(before["total_cad"]) - Decimal("71.03")
    assert (
        after["total_cad"]
        == prompt_data.income_expenses(money, month(), 1)["months"][0]["expenses_cad"]
    )
    assert after["categories"] == before["categories"]  # shares still add up to 100%
    assert after["refunded_more_than_spent"] == [{"category": "Shopping", "came_back_cad": "71.03"}]


def test_spending_ranks_the_merchants_and_the_biggest_purchases(money):
    """ "Which store do I spend the most at" was guessed from the newest 50 rows."""
    chequing = money.account_set.get(type="chequing")
    for day in range(1, 13):
        spend(money, chequing, "-30.00", "Groceries", date(2026, 10, day), merchant="Farm Boy")
    spend(money, chequing, "-200.00", "Shopping", date(2026, 10, 2), merchant="Bay")
    # Most of it was returned.
    spend(money, chequing, "150.00", "Shopping", date(2026, 10, 9), merchant="Bay")
    data, _ = chat.run_tool(money, "get_spending", {"period": "monthly"}, TODAY)
    assert [(m["merchant"], m["spent_cad"], m["purchases"]) for m in data["top_merchants"]] == [
        ("Farm Boy", "360.00", 12),
        ("Loblaws", "120.33", 1),
        ("Bay", "50.00", 1),
        ("Pizza Nova", "45.67", 1),
    ]
    assert data["biggest_purchases"][:2] == [
        {"date": "2026-10-02", "merchant": "Bay", "spent_cad": "200.00"},
        {"date": "2026-10-21", "merchant": "Loblaws", "spent_cad": "120.33"},
    ]
    found, _ = chat.run_tool(
        money, "find_transactions", {"start": "2026-10-01", "largest_first": True}, TODAY
    )
    assert [row["amount"] for row in found["transactions"]][:2] == ["2000.00", "-200.00"]


def test_spending_says_why_a_category_is_high(money):
    """One read: this month against the usual one, the budget, and where it went."""
    chequing = money.account_set.get(type="chequing")
    for day, amount in (
        (date(2026, 7, 2), "-60.00"),
        (date(2026, 8, 20), "-90.00"),
        (date(2026, 9, 30), "-30.00"),
        (date(2026, 10, 20), "-280.00"),
    ):
        spend(money, chequing, amount, "Dining", day, merchant="Sushi Bar")
    data, _ = chat.run_tool(
        money, "get_spending", {"period": "monthly", "categories": ["dining"]}, TODAY
    )
    asked = data["asked_for"]
    assert asked["total_cad"] == "325.67"
    assert asked["budgets"] == [
        {
            "line": "Dining: over by $25.67. $325.67 spent of $300.00.",
            "category": "Dining",
            "period": "monthly",
            "amount_cad": "300.00",
            "spent_cad": "325.67",
            "over_by_cad": "25.67",
        }
    ]
    # Never the whole of September beside it: the AI called that "the same stretch".
    assert asked["compared"] == (
        "By this day in September: $30.00. A whole month is usually $70.00 (the average of the "
        "last 3)."
    )
    past, _ = chat.run_tool(
        money,
        "get_spending",
        {"period": "monthly", "date": "2026-09-30", "categories": ["dining"]},
        TODAY,
    )
    assert past["asked_for"]["compared"].startswith("August: $90.00. ")
    assert [m["merchant"] for m in asked["top_merchants"]] == ["Sushi Bar", "Pizza Nova"]


def test_spending_since_an_earlier_day(money):
    data, label = chat.run_tool(
        money,
        "get_spending",
        {"period": "monthly", "since": "2026-09-01", "categories": ["Dining"]},
        TODAY,
    )
    assert data["asked_for"]["total_cad"] == "75.67" and data["total_cad"] == "196.00"
    assert (data["start"], data["end"], label) == (
        "2026-09-01",
        "2026-10-31",
        "Spending, Sep 1 to Oct 24",
    )
    with pytest.raises(chat.ToolInputError, match="after the period"):
        chat.run_tool(money, "get_spending", {"period": "daily", "since": "2026-10-30"}, TODAY)


def test_safe_to_spend_tool(money):
    """$254.33 of the $300 dining budget is left with 8 days to go (Oct 24 to 31): $31.79 a
    day, 2 days to Sunday. The answer comes first, in words."""
    data, label = chat.run_tool(money, "get_safe_to_spend", {}, TODAY)
    assert label == "Safe to spend"
    assert data["answer"].startswith(
        "$31.79 is safe to spend today, $63.58 in all through tomorrow. $254.33 is left"
    )
    assert list(data)[:3] == ["answer", "safe_to_spend_today_cad", "safe_to_spend_rest_of_week_cad"]
    assert data["left_in_budgets_this_month_cad"] == "254.33"
    assert data["budgets"] == [
        {"category": "Dining", "period": "monthly", "left_cad": "254.33", "per_day_cad": "31.79"}
    ]
    assert data["cash_less_credit_cards_cad"] == "1300.00"
    data, _ = chat.run_tool(money, "get_safe_to_spend", {"price": "$1,000"}, TODAY)
    assert data["answer"].startswith("Not within this month's budgets: $31.79 is safe to spend")
    assert "Jordan" not in json.dumps(data) and "Visa" not in json.dumps(data)
    for price in ("cheap", "0", "-5", "NaN"):
        with pytest.raises(chat.ToolInputError, match="price"):
            chat.run_tool(money, "get_safe_to_spend", {"price": price}, TODAY)


def test_income_expenses_with_averages(money, older):
    # October isn't over: it's shown, and the averages are August's and September's.
    data, _ = chat.run_tool(money, "get_income_expenses", {"months": 2}, TODAY)
    assert [
        (m["month"], m["income_cad"], m["expenses_cad"], m["net_cad"]) for m in data["months"]
    ] == [
        ("2026-09", "1800.00", "30.00", "1770.00"),
        ("2026-10", "2000.00", "166.00", "1834.00"),
    ]
    assert (data["average_income_cad"], data["average_expenses_cad"], data["average_net_cad"]) == (
        "900.00",
        "15.00",
        "885.00",
    )
    assert [m.get("so_far") for m in data["months"]] == [None, True]
    assert data["answer"] == (
        "On average $900.00 comes in and $15.00 is spent a month, so $885.00 is left "
        "(Aug to Sep 2026)."
    )
    assert "transactions_start_on" not in data


def test_the_assistants_average_is_the_runway_pages(client, money, older, monkeypatch):
    """It counted the month still going: "you spend $98.00 a month", beside a page's $15.00."""
    data, _ = chat.run_tool(money, "get_income_expenses", {"months": 3}, TODAY)
    page = runway.runway(money, TODAY, 3)
    assert Decimal(data["average_expenses_cad"]) == page.spending.average == Decimal("10.00")
    assert data["months_averaged"] == len(page.spending.spans) == 3
    profile = prompt_data.financial_profile(money, TODAY)["last_3_full_months"]
    assert profile["average_expenses_cad"] == data["average_expenses_cad"]
    client.force_login(money)
    monkeypatch.setattr("apps.planning.views.timezone.localdate", lambda *a, **k: TODAY)
    assert "$10.00" in client.get(reverse("runway")).content.decode()


def test_averages_leave_out_months_before_the_transactions_start(money):
    # They start on September 10: October is the only month to average, and the AI is told why.
    data = prompt_data.income_expenses(money, month(), 3, day=TODAY)
    assert (data["average_income_cad"], data["months_averaged"]) == (None, 0)
    assert data["answer"] == "There's no full month of transactions to average yet."
    spend(money, money.account_set.first(), "-4.00", "Dining", date(2026, 10, 30))
    data = prompt_data.income_expenses(money, month(), 3, day=date(2026, 11, 1))
    assert (data["average_income_cad"], data["average_expenses_cad"]) == ("2000.00", "170.00")
    assert (data["transactions_start_on"], data["months_averaged"]) == ("2026-09-10", 1)
    assert "transactions_start_on" in prompt_data.spending(money, month(date(2026, 9, 1)))
    assert "transactions_start_on" not in prompt_data.spending(money, month())
    profile = prompt_data.financial_profile(money, TODAY)["last_3_full_months"]
    assert profile["average_expenses_cad"] is None and profile["months_averaged"] == 0


def test_holdings_by_type_only(money):
    tfsa = banking.create_account(Actor.for_user(money), user=money, name="TFSA", type="tfsa")
    security = Security.objects.create(
        user=money, plaid_security_id="s1", name="Big Bank Corp", ticker="BBC", type="equity"
    )
    HoldingSnapshot.objects.create(
        user=money, account=tfsa, date=TODAY, security=security, quantity=2, value="500.00"
    )
    data = prompt_data.holdings(money, TODAY)
    assert data["by_type"] == [{"type": "Equity", "value_cad": "500.00", "share_percent": "100.0"}]
    assert "BBC" not in json.dumps(data) and "Big Bank" not in json.dumps(data)


def _returns_account(user, type, name):
    return banking.create_account(Actor.for_user(user), user=user, name=name, type=type)


def _balance(where, day, amount):
    BalanceSnapshot.objects.create(
        user=where.user, account=where, date=day, balance=Decimal(amount), currency="CAD"
    )


def _cash(where, day, amount, subtype, ref):
    InvestmentTransaction.objects.create(
        user=where.user,
        account=where,
        plaid_investment_transaction_id=f"ret-{ref}",
        date=day,
        type="cash",
        subtype=subtype,
        amount=Decimal(amount),
        currency="CAD",
        description="Jordan Quinlan 4519 0300",
    )


@pytest.fixture
def invested(alice):
    """Alice: TFSA 1 from $1,000 to $1,100 over 2025 (a $20 dividend, a $5 fee), TFSA 2
    with $500 put in on 2026-03-01 and worth $520 on 2026-09-01 (from its first activity, so
    no annual rate), an RRSP with one balance and a chequing account (not listed)."""
    first = _returns_account(alice, "tfsa", "Jordan Quinlan TFSA 4519")
    _balance(first, date(2025, 1, 1), "1000.00")
    _cash(first, date(2025, 4, 1), "20.00", "dividend", 1)
    InvestmentTransaction.objects.create(
        user=alice,
        account=first,
        plaid_investment_transaction_id="ret-fee",
        date=date(2025, 5, 1),
        type="fee",
        subtype="account fee",
        amount=Decimal("-5.00"),
        currency="CAD",
    )
    _balance(first, date(2026, 1, 1), "1100.00")
    second = _returns_account(alice, "tfsa", "Quinlan Wealthsimple TFSA 7788")
    _cash(second, date(2026, 3, 1), "500.00", "deposit", 2)
    HoldingSnapshot.objects.create(
        user=alice,
        account=second,
        date=date(2026, 9, 1),
        security=Security.objects.create(
            user=alice, plaid_security_id="r1", name="Big Bank Corp", ticker="BBC", type="etf"
        ),
        quantity=2,
        value="520.00",
    )
    rrsp = _returns_account(alice, "rrsp", "Jordan's RRSP 9911")
    _balance(rrsp, date(2026, 1, 1), "300.00")
    _returns_account(alice, "chequing", "Jordan's chequing")
    return alice


def test_investment_returns_tool(invested):
    data, label = chat.run_tool(invested, "get_investment_returns", {}, TODAY)
    assert label == "Investment returns"
    assert list(data) == ["total", "accounts", "note"]
    assert data["total"] == {
        "accounts_counted": 2,
        "gain_cad": "120.00",
        "gain_percent": "8.0",
        "annual_return_percent": data["total"]["annual_return_percent"],
        "value_cad": "1620.00",
        "net_money_put_in_cad": "1500.00",
        "dividends_and_interest_cad": "20.00",
        "fees_and_tax_cad": "5.00",
        "since": "2025-01-01",
        "value_as_of": "2026-09-01",
    }
    assert data["total"]["annual_return_percent"] is not None
    rrsp, first, second = data["accounts"]
    assert first == {
        "account": "TFSA 1",
        "currency": "CAD",
        "gain_cad": "100.00",
        "gain_percent": "10.0",
        "annual_return_percent": "10.0",
        "value_cad": "1100.00",
        "net_money_put_in_cad": "1000.00",
        "dividends_and_interest_cad": "20.00",
        "fees_and_tax_cad": "5.00",
        "since": "2025-01-01",
        "value_as_of": "2026-01-01",
    }
    assert list(first)[:3] == ["account", "currency", "gain_cad"]
    assert second["account"] == "TFSA 2"
    assert (second["gain_cad"], second["gain_percent"]) == ("20.00", "4.0")
    assert second["annual_return_percent"] is None
    assert second["notes"] == [
        "Counted from the first activity on record (Mar 1, 2026), assuming the account was "
        "empty before it. Import older activity if it wasn't."
    ]
    assert rrsp == {
        "account": "RRSP",
        "currency": "CAD",
        "no_return_because": "Returns need a second balance or some activity to compare with.",
    }
    text = json.dumps(data)
    for secret in ("Jordan", "Quinlan", "Wealthsimple", "4519", "7788", "9911", "BBC", "Big Bank"):
        assert secret not in text


def test_investment_returns_tool_schema_and_toolset():
    tool = chat.ALL_TOOLS["get_investment_returns"]
    validate(tool["parameters"], {})
    assert "get_investment_returns" in toolsets.TOOLSETS["accounts"].tools


def test_investment_returns_tool_without_accounts(alice, bob):
    _returns_account(alice, "chequing", "Jordan's chequing")
    other = _returns_account(bob, "tfsa", "Bob's TFSA")
    _balance(other, date(2025, 1, 1), "10.00")
    _balance(other, date(2026, 1, 1), "20.00")
    data, _ = chat.run_tool(alice, "get_investment_returns", {}, TODAY)
    assert data == {"error": "No TFSA, FHSA, RRSP or non-registered investment accounts yet."}
    _returns_account(alice, "tfsa", "Jordan's TFSA")
    data, _ = chat.run_tool(alice, "get_investment_returns", {}, TODAY)
    assert data["total"] is None
    assert data["accounts"] == [
        {"account": "TFSA", "currency": "CAD", "no_return_because": "No balance or holdings yet."}
    ]


def test_transaction_search(money):
    start, end = date(2026, 9, 1), TODAY
    data = prompt_data.transaction_search(money, start, end, category="dining")
    assert data["count"] == 2 and data["totals"] == {"CAD": "-75.67"}
    assert [t["amount"] for t in data["transactions"]] == ["-45.67", "-30.00"]
    assert set(data["transactions"][0]) == {
        "ref",
        "date",
        "merchant",
        "amount",
        "currency",
        "category",
        "kind",
    }
    limited = prompt_data.transaction_search(money, start, end, limit=2)
    assert (limited["count"], len(limited["transactions"]), limited["more_not_shown"]) == (5, 2, 3)
    assert limited["totals"] == {"CAD": "3604.00"}
    assert prompt_data.transaction_search(money, start, end, merchant="loblaw")["count"] == 1
    assert prompt_data.transaction_search(money, start, end, kind="income")["count"] == 2
    unknown = prompt_data.transaction_search(money, start, end, category="Yachts")
    assert unknown["error"] and "Dining" in unknown["categories"]


def test_transaction_search_includes_subcategories(money):
    dining = Category.objects.get(user=money, name="Dining")
    Category.objects.create(user=money, name="Coffee", parent=dining)
    account = money.account_set.first()
    spend(money, account, "-4.50", "Coffee", TODAY, merchant="Cafe")
    data = prompt_data.transaction_search(money, date(2026, 10, 1), TODAY, category="Dining")
    assert data["count"] == 2 and data["totals"] == {"CAD": "-50.17"}


def test_week_tightening_tool(money, older):
    data, label = chat.run_tool(money, "get_week_tightening", {}, TODAY)
    assert label == "Tightening this week"
    assert (data["start"], data["end"], data["days_left_including_today"]) == (
        "2026-10-19",
        "2026-10-25",
        2,
    )
    # Dining's usual week is Sep 10's $30.00 over 8 weeks; less 20% rounds down to $0, so the
    # cap is what's already spent. Groceries has no usual week and no budget: no cap.
    assert data["categories"] == [
        {
            "category": "Dining",
            "spent_this_week_cad": "45.67",
            "usual_week_cad": "3.75",
            "budget_this_week_cad": "69.04",
            "over_budget_pace": False,
            "suggested_weekly_cap_cad": "45.67",
            "left_this_week_cad": "0.00",
            "per_day_left_cad": "0.00",
            "saves_vs_usual_week_cad": "0.00",
        }
    ]
    assert set(data) >= {"total_saves_vs_usual_week_cad", "saves_per_month_if_kept_cad"}


def test_financial_profile(money, older):
    profile = prompt_data.financial_profile(money, TODAY)
    assert profile["net_worth"]["net_worth_cad"] == "1300.00"
    names = [refs.stand_in(money.account_set.get(type=t)) for t in ("chequing", "credit_card")]
    assert profile["accounts"] == [
        f"{names[0]}: Chequing, $1,500.00",
        f"{names[1]}: Credit card, $200.00 owed",
    ]
    assert profile["this_month"]["spent_so_far_cad"] == "166.00"
    assert profile["this_month"]["most_went_to"][0] == "Groceries: $120.33 (72.5%)"
    assert profile["last_3_full_months"]["from"] == "2026-07"
    assert profile["last_3_full_months"]["average_income_cad"] == "600.00"
    assert profile["budgets_this_month"] == ["Dining: $254.33 left. $45.67 spent of $300.00."]


# --- The cached profile ---


def test_the_profile_is_cached_until_its_data_changes(money, monkeypatch):
    built = []
    real = prompt_data.financial_profile
    monkeypatch.setattr(
        prompt_data, "financial_profile", lambda u, d: built.append(d) or real(u, d)
    )
    first = chat.profile_for(money, TODAY)
    assert chat.profile_for(money, TODAY) == first
    assert len(built) == 1
    assert json.loads(FinancialProfile.objects.get(user=money).content) == first

    row = spend(money, money.account_set.first(), "-10.00", "Dining", TODAY)
    chat.profile_for(money, TODAY)
    assert len(built) == 2
    row.delete()
    chat.profile_for(money, TODAY)
    assert len(built) == 3
    chat.profile_for(money, TODAY + timedelta(days=1))
    assert len(built) == 4
    assert FinancialProfile.objects.filter(user=money).count() == 1


def test_profiles_are_per_user(money, bob):
    chat.profile_for(money, TODAY)
    assert chat.profile_for(bob, TODAY)["net_worth"]["net_worth_cad"] == "0.00"


# --- A turn ---


def ask(user, text="How much did I spend on dining?", conversation=None, seconds=200):
    return chat.ask(user, conversation, text, TimeBudget(seconds), today=TODAY)


@pytest.fixture
def ready(money):
    from .conftest import make_key, make_settings

    make_key(money)
    make_settings(money, enabled=True)
    return money


def test_a_plain_answer_is_saved_with_the_question(ready, fake_llm):
    fake_llm.replies = [reply("You spent $45.67 on dining.", tokens_in=100, tokens_out=20)]
    turn = ask(ready)
    request = fake_llm.calls[0][3]
    assert request.model == "openai/gpt-oss-120b"
    assert [m["role"] for m in request.messages] == ["system", "user"]
    assert '"net_worth_cad": "$1,300.00"' in request.messages[0]["content"]
    assert (
        "Never recommend buying, selling or holding a specific stock"
        in request.messages[0]["content"]
    )
    # A spending question picks no toolset: the core reads and use_tools only.
    assert [tool["name"] for tool in request.tools] == [*toolsets.CORE, "use_tools"]
    assert turn.answer.toolsets == []
    assert turn.conversation.title == "How much did I spend on dining?"
    assert [(m.role, m.content) for m in turn.conversation.messages.all()] == [
        ("user", "How much did I spend on dining?"),
        ("assistant", "You spent $45.67 on dining."),
    ]
    assert (turn.answer.tokens_in, turn.answer.tokens_out) == (100, 20)
    assert turn.answer.unverified_numbers == [] and turn.answer.investment_note is False


def test_earlier_turns_go_with_a_new_question(ready, fake_llm):
    fake_llm.replies = [reply("You spent $45.67.")]
    turn = ask(ready)
    ask(ready, "And groceries?", conversation=turn.conversation)
    sent = fake_llm.calls[1][3].messages
    assert [(m["role"], m["content"]) for m in sent[1:]] == [
        ("user", "How much did I spend on dining?"),
        ("assistant", "You spent $45.67."),
        ("user", "And groceries?"),
    ]
    assert turn.conversation.messages.count() == 4


def test_the_model_hears_what_became_of_its_proposals(ready, fake_llm):
    """It called a transfer confirmed a minute before "the pending proposal" (ISSUE-410)."""

    fake_llm.replies = []
    for category, amount in (("Dining", "200"), ("Groceries", "300"), ("Groceries", "310")):
        budget = json.dumps({"category": category, "amount": amount, "period": "monthly"})
        fake_llm.replies += [
            reply(tool_calls=[RawToolCall("c1", "set_category_budget", budget)]),
            reply("Drafted. Confirm it."),
        ]
    turn = ask(ready, "Set my dining budget to 200")
    ask(ready, "And groceries to 300", conversation=turn.conversation)
    proposals.confirm(ready, turn.conversation.proposals.first())
    ask(ready, "No, 310", conversation=turn.conversation)
    ask(ready, "Did that work?", conversation=turn.conversation)
    system = fake_llm.calls[-1][3].messages[0]["content"]
    listed = system.split("whatever earlier answers say:\n")[1].splitlines()
    assert ["Dining" in listed[0], "Groceries" in listed[1], "$310.00" in listed[2]] == [True] * 3
    assert listed[0].endswith(": confirmed: it's done, and the tools' figures include it.")
    assert listed[1].endswith(": replaced by a later one.")
    assert listed[2].endswith(": still waiting for the user to confirm.")
    assert "whatever earlier answers say" not in fake_llm.calls[0][3].messages[0]["content"]


def lunch(amount, merchant="Lunch"):
    said = {"direction": "spent", "amount": amount, "merchant": merchant, "account": "cash"}
    return RawToolCall(f"c-{merchant}", "add_transaction", json.dumps(said))


def heard_of_earlier(call):
    """What the tool results of a model call's messages say about the chat's earlier cards."""
    results = [json.loads(m["content"]) for m in call[3].messages if m["role"] == "tool"]
    return [result.get("earlier", "") for result in results]


def test_the_model_hears_which_card_a_correction_replaces(ready, fake_llm):
    """After "no, 16" it told the user to reject the $14.50 card, already closed (ISSUE-926)."""
    fake_llm.replies = [
        reply(tool_calls=[lunch("14.50")]),
        reply("Confirm it below."),
        reply(tool_calls=[lunch("16")]),
        reply("It takes the $14.50 one's place."),
    ]
    turn = ask(ready, "I paid $14.50 cash for lunch")
    assert heard_of_earlier(fake_llm.calls[1]) == [""]  # nothing earlier: nothing said
    second = ask(ready, "no, 16", conversation=turn.conversation)
    [said] = heard_of_earlier(fake_llm.calls[3])
    assert "the earlier “Add “Lunch”: $14.50 spent on " in said
    assert "stops waiting by itself" in said and "kept" not in said
    assert second.answer.unverified_numbers == []
    assert [p.pk for p in proposals.waiting(ready)] == [second.proposals[0].pk]


def test_each_of_two_corrections_hears_of_its_own_card(ready, fake_llm):
    fake_llm.replies = [
        reply(tool_calls=[lunch("14.50"), lunch("8", "Parking")]),
        reply("Confirm them below."),
        reply(tool_calls=[lunch("16"), lunch("9", "Parking"), lunch("3", "Bus")]),
        reply("Both corrected."),
    ]
    turn = ask(ready, "I paid cash: $14.50 for lunch, $8 for parking")
    ask(ready, "no, 16 and 9, and 3 for the bus", conversation=turn.conversation)
    first, second, third = heard_of_earlier(fake_llm.calls[3])
    assert ("$14.50" in first, "$8.00" in first) == (True, False)
    assert ("$14.50" in second, "$8.00" in second) == (False, True)
    assert third == ""


def test_the_model_hears_that_a_kept_card_waits_too(ready, fake_llm):
    fake_llm.replies = []
    for amount in ("4", "6", "7"):
        fake_llm.replies += [reply(tool_calls=[lunch(amount, "Coffee")]), reply("Drafted.")]
    turn = ask(ready, "$4 cash for a coffee")
    first = turn.proposals[0]
    ask(ready, "and $6 for a coffee", conversation=turn.conversation)
    proposals.restore(ready, first)
    # Adjusted since: the model hears the card as it is now.
    changed = {"direction": "spent", "amount": "4.25", "merchant": "Coffee"}
    form = proposals.tweak_form(first, {**changed, "date": first.args_data["date"]})
    assert form.is_valid(), form.errors
    proposals.tweak(ready, first, form)
    ask(ready, "no, 7", conversation=turn.conversation)
    [said] = heard_of_earlier(fake_llm.calls[5])
    replaced, kept = said.split("The user kept ")
    assert "$6.00" in replaced and "stops waiting by itself" in replaced
    assert "$4.25" in kept and "waits as well" in kept


def test_history_is_capped(ready, fake_llm, monkeypatch):
    monkeypatch.setattr(chat, "HISTORY_MESSAGES", 2)
    turn = ask(ready, "One")
    ask(ready, "Two", conversation=turn.conversation)
    ask(ready, "Three", conversation=turn.conversation)
    sent = fake_llm.calls[2][3].messages
    assert [m["content"] for m in sent[1:]] == ["Two", "ok", "Three"]


def test_tool_rounds_send_python_numbers_back(ready, fake_llm):
    fake_llm.replies = [
        reply(
            tool_calls=[
                RawToolCall("c1", "get_spending", '{"period": "monthly"}'),
                RawToolCall("c2", "get_budgets", '{"period": "monthly", "date": "2026-10-01"}'),
            ]
        ),
        reply("Dining: $45.67 of $300.00, $254.33 left."),
    ]
    turn = ask(ready, "How much of my dining budget is left?")
    second = fake_llm.calls[1][3].messages
    assistant, spending, budgets = second[-3:]
    assert [c["name"] for c in assistant["tool_calls"]] == ["get_spending", "get_budgets"]
    assert spending["tool_call_id"] == "c1"
    assert json.loads(spending["content"])["total_cad"] == "$166.00"
    assert json.loads(budgets["content"])["budgets"][0]["remaining_cad"] == "$254.33"
    assert turn.answer.tools_used == ["Spending, October 2026", "Budgets, October 2026"]
    assert turn.answer.unverified_numbers == []


def test_a_bad_tool_argument_goes_back_as_an_error(ready, fake_llm):
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "find_transactions", '{"start": "last week"}')]),
        reply("Which dates?"),
    ]
    turn = ask(ready, "Show my transactions from last week")
    tool = fake_llm.calls[1][3].messages[-1]
    assert json.loads(tool["content"]) == {"error": "Dates must be YYYY-MM-DD."}
    assert turn.answer.tools_used == []


def test_find_transactions_defaults_to_the_last_30_days(ready):
    data, label = chat.run_tool(ready, "find_transactions", {}, TODAY)
    assert (data["start"], data["end"], label) == ("2026-09-24", "2026-10-24", "Transactions")
    assert data["count"] == 3
    with pytest.raises(chat.ToolInputError):
        chat.run_tool(
            ready, "find_transactions", {"start": "2026-10-24", "end": "2026-10-01"}, TODAY
        )
    with pytest.raises(chat.ToolInputError):
        chat.run_tool(ready, "get_income_expenses", {"months": 3, "end_month": "Oct"}, TODAY)


def test_tools_only_read_the_users_own_data(ready, bob):
    data, _ = chat.run_tool(bob, "find_transactions", {"start": "2026-01-01"}, TODAY)
    assert data["count"] == 0
    data, _ = chat.run_tool(bob, "get_accounts", {}, TODAY)
    assert data["accounts"] == []


def test_a_turn_that_never_stops_calling_tools_saves_nothing(ready, fake_llm):
    fake_llm.replies = [reply(tool_calls=[RawToolCall("c1", "get_accounts", "{}")])]
    with pytest.raises(chat.ChatError, match="one part of it at a time"):
        ask(ready)
    assert len(fake_llm.calls) == chat.MAX_ROUNDS
    assert not Conversation.objects.exists() and not ChatMessage.objects.exists()


def test_the_last_call_is_told_to_answer(ready, fake_llm):
    looking = reply(tool_calls=[RawToolCall("c1", "get_accounts", "{}")])
    fake_llm.replies = [looking] * (chat.MAX_ROUNDS - 1) + [reply("You have three accounts.")]
    assert ask(ready).answer.content == "You have three accounts."
    told = [m["content"] for m in fake_llm.calls[-1][3].messages if chat.LAST_STEP in m["content"]]
    assert told == [fake_llm.calls[-1][3].messages[-1]["content"]]


@pytest.mark.parametrize("reason", ["length", "max_tokens"])
def test_an_answer_cut_off_is_asked_for_again_shorter(ready, fake_llm, reason):
    """An answer that stopped mid-sentence was saved as if it were finished."""
    half = reply("Your biggest payees aren't stores: Northdale", finish_reason=reason)
    fake_llm.replies = [half, reply("Loblaws, $120.33.")]
    turn = ask(ready)
    assert turn.answer.content == "Loblaws, $120.33."
    asked = [m["content"] for m in fake_llm.calls[-1][3].messages]
    assert asked[-1].endswith(chat.BE_SHORT) and sum(chat.BE_SHORT in m for m in asked) == 1
    assert chat.BE_SHORT not in turn.question.content


def test_an_answer_cut_off_twice_says_so(ready, fake_llm):
    fake_llm.replies = [reply("Your biggest payees aren't", finish_reason="length")]
    turn = ask(ready)
    assert len(fake_llm.calls) == 2
    assert turn.answer.content == f"Your biggest payees aren't…\n\n{chat.CUT_SHORT}"
    # All thinking and no answer: an error, and nothing saved.
    fake_llm.replies = [reply("", finish_reason="length")]
    with pytest.raises(chat.ChatError, match="empty answer"):
        ask(ready, conversation=turn.conversation)


def test_a_cut_off_last_call_isnt_asked_again(ready, fake_llm):
    looking = reply(tool_calls=[RawToolCall("c1", "get_accounts", "{}")])
    half = reply("You have", finish_reason="length")
    fake_llm.replies = [looking] * (chat.MAX_ROUNDS - 1) + [half]
    assert ask(ready).answer.content.endswith(chat.CUT_SHORT)
    assert len(fake_llm.calls) == chat.MAX_ROUNDS


def test_a_proposal_survives_a_model_that_never_answers(ready, fake_llm):
    looking = reply(tool_calls=[RawToolCall("c1", "get_accounts", "{}")])
    said = {"category": "Dining", "amount": "200.00", "period": "monthly"}
    budget = RawToolCall("c2", "set_category_budget", json.dumps(said))
    fake_llm.replies = [reply(tool_calls=[budget]), looking]
    turn = ask(ready, "Set a dining budget of $200")
    assert turn.answer.content.startswith("Here's what I'd change.")
    assert len(turn.proposals) == 1


def test_no_call_starts_without_enough_time_left(ready, fake_llm):
    with pytest.raises(chat.ChatError, match="ran out of time"):
        ask(ready, seconds=chat.SECONDS_PER_CALL - 1)
    assert fake_llm.calls == []


@pytest.mark.parametrize(
    "error, message",
    [
        # A daily limit (hours away) is still an error; a minute's limit waits
        # (test_chat_waits.py).
        (providers.RateLimited(retry_after=3 * 3600), "rate limit is used up for now"),
        (providers.ProviderError("http_500"), "didn't answer"),
    ],
)
def test_gateway_errors_save_nothing(ready, fake_llm, error, message):
    fake_llm.replies = [error]
    with pytest.raises(chat.ChatError, match=message):
        ask(ready)
    assert not ChatMessage.objects.exists()


def test_an_empty_answer_is_an_error(ready, fake_llm):
    fake_llm.replies = [reply("   ")]
    with pytest.raises(chat.ChatError, match="empty"):
        ask(ready)


def test_ai_off_sends_nothing(money, fake_llm):
    with pytest.raises(chat.ChatError, match="AI is off"):
        ask(money)
    assert fake_llm.calls == []


def test_a_flagged_question_is_blocked_not_redacted(ready, fake_llm):
    with pytest.raises(chat.ChatError, match="card number"):
        ask(ready, "Why was card 4111111111111111 charged?")
    assert fake_llm.calls == []
    assert not ChatMessage.objects.exists()


@pytest.mark.parametrize("text, error", [("  ", "Type a question"), ("x" * 1001, "under 1000")])
def test_questions_are_checked(ready, fake_llm, text, error):
    with pytest.raises(Exception, match=error):
        ask(ready, text)
    assert fake_llm.calls == []


def test_a_full_chat_takes_no_more(ready, fake_llm, monkeypatch):
    turn = ask(ready)
    monkeypatch.setattr(chat, "MAX_MESSAGES", 2)
    with pytest.raises(Exception, match="Start a new one"):
        ask(ready, "More?", conversation=turn.conversation)


def test_deleting_a_chat_is_audited_without_its_content(ready, fake_llm):
    from apps.core.models import AuditEvent

    turn = ask(ready)
    chat.delete_conversation(Actor.for_user(ready), turn.conversation)
    assert not ChatMessage.objects.exists()
    event = AuditEvent.objects.filter(user=ready, object_type="ai.conversation").get()
    assert event.action == "delete" and "dining" not in json.dumps(event.changes)


# --- Checks on the answer ---


def test_numbers_the_app_didnt_compute_are_listed(ready, fake_llm):
    fake_llm.replies = [
        reply("Net worth $1,300.00. You could save $999.99 a month, 12% more, in 3 months by 2027.")
    ]
    turn = ask(ready)
    assert turn.answer.unverified_numbers == ["999.99"]


def test_the_model_reads_amounts_as_the_app_writes_them():
    data = {
        "net_cad": "-1484.81",
        "left_cad": None,
        "totals": {"CAD": "-310.20", "USD": "5.00"},
        "accounts": [{"currency": "USD", "balance": "1373.74", "balance_cad": "1900.00"}],
        "transactions": [{"amount": "-45.20", "date": "2026-10-24", "ref": "txn-abcdefgh"}],
        "share_percent": "21.80",
    }
    assert json.loads(chat.for_model(data)) == {
        "net_cad": "-$1,484.81",
        "left_cad": None,
        "totals": {"CAD": "-$310.20", "USD": "$5.00 USD"},
        "accounts": [{"currency": "USD", "balance": "$1,373.74 USD", "balance_cad": "$1,900.00"}],
        "transactions": [{"amount": "-$45.20", "date": "2026-10-24", "ref": "txn-abcdefgh"}],
        "share_percent": "21.80",
    }


def test_dates_in_an_answer_are_written_in_words(ready, fake_llm):
    fake_llm.replies = [
        reply("From 2026-10-01 to 2026-10-24; next on 2027-02-04, then 2027-03. Not 2026-13-45.")
    ]
    assert ask(ready).answer.content == (
        "From Oct 1 to Oct 24; next on Feb 4, 2027, then March 2027. Not 2026-13-45."
    )


def test_unverified_numbers():
    context = ['{"spent_cad": "1234.50", "share_percent": "18.3", "net_cad": "-75.00"}']
    assert chat.unverified_numbers("$1,234.50 is 18.3% and -$75.00 net", context) == []
    assert chat.unverified_numbers("About $1,235 or 1234.5", context) == ["1,235"]
    assert chat.unverified_numbers("On 2026-10-24, 3 items, in 2025", context) == []


def test_investing_answers_carry_the_education_note(ready, fake_llm):
    fake_llm.replies = [reply("I can't recommend specific stocks. A TFSA holds investments.")]
    turn = ask(ready, "Which stock should I buy?")
    assert turn.answer.investment_note is True
    assert chat.touches_investing("What's an ETF?") and not chat.touches_investing("Dining?")


def test_the_education_note_is_only_under_answers_about_investing():
    accounts = "You owe $412.35 on your credit card. Your TFSA and savings owe nothing."
    assert not chat.touches_investing("How much do I owe?", accounts)
    assert not chat.touches_investing("How do I add my wife?", "You can't share a sign-in yet.")
    assert not chat.touches_investing("Can I share this app?")
    assert chat.touches_investing("What can I do with $500?", "Some people buy index funds.")
    assert chat.touches_investing("Is my TFSA doing well?")
    assert chat.touches_investing("How is it doing?", "Up 3%.", ["Investment returns"])


def test_every_tool_is_read_only_or_a_proposal_and_strict():
    for tool in chat.READ_TOOLS:
        assert tool["name"].startswith(("get_", "find_"))
    assert chat.TOOLS == chat.READ_TOOLS + proposals.TOOLS
    for tool in chat.TOOLS:
        assert tool["parameters"]["additionalProperties"] is False
        if not tool["parameters"]["required"]:
            validate(tool["parameters"], {})
    validate(chat.TOOLS[1]["parameters"], {"period": "weekly", "date": "2026-10-24"})


def test_chat_text_escapes_and_formats():
    html = chat_text("**Total**: $5 <script>x</script>\n\n- one\n* two\n1. three\n### Head")
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<strong>Total</strong>" in html
    assert "<ul><li>one</li><li>two</li></ul><ol><li>three</li></ol>" in html
    assert html.endswith("<p>Head</p>")


def test_numbered_steps_keep_their_numbers():
    assert chat_text("1. one\n2. two") == "<ol><li>one</li><li>two</li></ol>"
    html = chat_text("1. one\n\n2. two\n- note")
    assert html == '<ol><li>one</li></ol><ol start="2"><li>two</li></ol><ul><li>note</li></ul>'


def test_gateway_messages_from_a_turn_are_valid(ready, fake_llm):
    """The messages a turn builds pass the gateway's own checks (it raises otherwise)."""
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("", "get_accounts", "{}")]),
        reply("Your net worth is $1,300.00."),
    ]
    ask(ready)
    gateway._check_messages(fake_llm.calls[1][3].messages)


def test_runway_tool(alice):
    """$2,000 in chequing and September's $1,000 of spending: Oct 25-31 spends $225.81, November
    $1,000, and the $774.19 left lasts 23 full days into December."""
    actor = Actor.for_user(alice)
    chequing = banking.create_account(
        actor,
        user=alice,
        name="Jordan's chequing",
        type="chequing",
        last4="4567",
        opening_balance=Decimal("2000.00"),
        balance_date=TODAY,
    )
    spend(alice, chequing, "-500.00", "Groceries", date(2026, 9, 1))
    spend(alice, chequing, "-500.00", "Groceries", date(2026, 9, 30))
    data, label = chat.run_tool(alice, "get_runway", {}, TODAY)
    assert label == "Runway"
    assert data["liquid_savings_cad"] == "2000.00"
    assert data["spending_months_averaged"] == ["2026-09"]
    assert data["average_monthly_spending_cad"] == "1000.00"
    assert list(data)[0] == "answer"
    assert data["answer"] == (
        "Your savings last about 2 months, until around Dec 24, with no planned income to add "
        "in that time."
    )
    assert "if_asked_with_tfsa_and_non_registered_too" not in data
    assert data["months"][0] == {
        "month": "2026-10",
        "from": "2026-10-25",
        "planned_income_cad": "0.00",
        "spending_cad": "225.81",
        "savings_at_month_end_cad": "1774.19",
    }
    assert len(data["months"]) == 3  # up to December, when it runs out
    assert "Jordan" not in json.dumps(data) and "4567" not in json.dumps(data)
    validate(chat.TOOLS[[t["name"] for t in chat.TOOLS].index("get_runway")]["parameters"], {})
    data, _ = chat.run_tool(alice, "get_runway", {"months": 12}, TODAY)
    assert data["spending_months_averaged"] == ["2026-09"]
    with pytest.raises(chat.ToolInputError):
        chat.run_tool(alice, "get_runway", {"months": 5}, TODAY)


def test_terms_tool(alice):
    """The runway above ($774.19 on 30 November) carries a December school term with $800 of
    rent: 0.968 of its 31 days, so it runs out on 30 December, $25.81 short."""
    from apps.planning.models import RecurringExpense, Term
    from apps.users.services import set_term_mode

    actor = Actor.for_user(alice)
    set_term_mode(actor, True)
    chequing = banking.create_account(
        actor,
        user=alice,
        name="Jordan's chequing",
        type="chequing",
        last4="4567",
        opening_balance=Decimal("2000.00"),
        balance_date=TODAY,
    )
    spend(alice, chequing, "-500.00", "Groceries", date(2026, 9, 1))
    spend(alice, chequing, "-500.00", "Groceries", date(2026, 9, 30))
    Term.objects.create(
        user=alice,
        kind="coop",
        name="Co-op at Jordan's firm",
        start_date=date(2026, 9, 1),
        end_date=date(2026, 11, 30),
    )
    school = Term.objects.create(
        user=alice,
        kind="school",
        name="Jordan's school term",
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 31),
    )
    RecurringExpense.objects.create(
        user=alice, label="Jordan's rent", amount="800", start_date="2026-12-01", term=school
    )
    data, label = chat.run_tool(alice, "get_terms", {}, TODAY)
    assert label == "Terms"
    assert list(data) == ["school_term", "terms", "note"]
    assert data["school_term"] == {
        "ref": refs.ref(school),
        "start": "2026-12-01",
        "end": "2026-12-31",
        "status": "upcoming",
        "savings_last_the_whole_term": False,
        "savings_run_out_on": "2026-12-30",
        "savings_at_start_cad": "774.19",
        "savings_at_end_cad": "-25.81",
        "weekly_allowance_cad": "-5.83",
        "budgets_per_week_cad": "0.00",
        "savings_must_cover_cad": "800.00",
        "weeks": "4.4",
        "coop_before_it_left_over_cad": "0.00",
    }
    assert [(t["kind"], t["status"], t["counted_from"]) for t in data["terms"]] == [
        ("coop", "current", "2026-10-25"),
        ("school", "upcoming", "2026-12-01"),
    ]
    assert data["terms"][1]["planned_spending_cad"] == "800.00"
    assert data["terms"][1]["ref"] == refs.ref(school)
    assert "Jordan" not in json.dumps(data) and "4567" not in json.dumps(data)
    tools = chat.tools_for(alice)
    names = [t["name"] for t in tools]
    assert "get_terms" in names
    assert "get_terms" not in [t["name"] for t in chat.tools_for(alice, ["budgets"])]
    validate(tools[names.index("get_terms")]["parameters"], {})


def test_terms_tool_only_with_term_mode(alice):
    from apps.planning.models import Term
    from apps.users.services import set_term_mode

    assert "get_terms" not in [t["name"] for t in chat.tools_for(alice)]
    every = {t["name"] for t in chat.tools_for(alice)}
    assert every == {t["name"] for t in chat.TOOLS} - {"update_term"} | {"use_tools"}
    with pytest.raises(chat.ToolInputError):
        chat.run_tool(alice, "get_terms", {}, TODAY)
    set_term_mode(Actor.for_user(alice), True)
    data, _ = chat.run_tool(alice, "get_terms", {}, TODAY)
    assert data["error"]
    Term.objects.create(
        user=alice, kind="coop", name="X", start_date=date(2026, 1, 5), end_date=date(2026, 4, 30)
    )
    data, _ = chat.run_tool(alice, "get_terms", {}, TODAY)
    assert data["school_term"] is None and data["terms"][0]["status"] == "past"


def test_runway_tool_without_data(alice):
    data, _ = chat.run_tool(alice, "get_runway", {}, TODAY)
    assert data["error"] and data["average_monthly_spending_cad"] is None


def test_goals_and_funds_tool(alice):
    """A $1,200 trip by 31 March with $50 added on 10 October (October needs $200, $150 still),
    a $500 laptop fund linked to a $2,000 chequing account (reached), and a $10,000 car goal by
    31 August with $1,000 already saved, linked to nothing."""
    from apps.ai import refs
    from apps.budgets.models import FundAdjustment

    chequing = banking.create_account(
        Actor.for_user(alice),
        user=alice,
        name="Jordan's chequing",
        type="chequing",
        last4="4567",
        opening_balance=Decimal("2000.00"),
        balance_date=TODAY,
    )
    trip = SinkingFund.objects.create(
        user=alice,
        name="Jordan's Japan trip",
        target_amount="1200.00",
        start_date=date(2026, 10, 1),
        target_date=date(2027, 3, 31),
    )
    FundAdjustment.objects.create(user=alice, fund=trip, date=date(2026, 10, 10), amount="50.00")
    SinkingFund.objects.create(
        user=alice,
        name="Laptop 4567",
        target_amount="500.00",
        start_date=date(2026, 10, 1),
        target_date=date(2026, 12, 31),
        frequency="yearly",
        account=chequing,
    )
    car = SinkingFund.objects.create(
        user=alice,
        kind=FundKind.GOAL,
        name="Jordan's car",
        target_amount="10000.00",
        start_date=date(2026, 10, 1),
        target_date=date(2027, 8, 31),
        starting_amount="1000.00",
    )
    data, label = chat.run_tool(alice, "get_goals_and_funds", {}, TODAY)
    assert label == "Goals and sinking funds"
    assert list(data) == [
        "answer",
        "to_put_by_this_month_cad",
        "still_needed_this_month_cad",
        "to_put_by_this_week_cad",
        "items",
        "note",
    ]
    # The laptop's month began with no balance yet: $500 / 3 months; the car $9,000 / 11.
    assert data["to_put_by_this_month_cad"] == "1184.86"
    assert data["still_needed_this_month_cad"] == "968.19"
    laptop, trip_data, car_data = data["items"]
    assert laptop["kind"] == "sinking fund" and laptop["ref"].startswith("fund-")
    assert laptop["status"] == "reached" and laptop["saved_cad"] == "2000.00"
    assert laptop["repeats"] == "yearly"
    assert trip_data == {
        "line": f"{{{refs.ref(trip)}}}: behind by $102.49. $50.00 of $1,200.00 saved, due "
        "Mar 31, 2027. It needs $150.00 more this month.",
        "kind": "sinking fund",
        "ref": refs.ref(trip),
        "target_cad": "1200.00",
        "needed_by": "2027-03-31",
        "saved_cad": "50.00",
        "status": "behind",
        "per_month_cad": "200.00",
        "per_week_cad": "47.92",
        "left_to_save_cad": "1150.00",
        "repeats": "once",
    }
    assert data["answer"] == (
        f"Reached: {{{laptop['ref']}}}. Behind: {{{refs.ref(trip)}}}. "
        f"On track: {{{refs.ref(car)}}}. They need $968.19 more this month in all."
    )
    assert car_data["kind"] == "goal" and car_data["ref"] == refs.ref(car)
    assert car_data["ref"].startswith("goal-") and "repeats" not in car_data
    assert car_data["per_month_cad"] == "818.19" and car_data["saved_cad"] == "1000.00"
    # A ref's random letters may spell anything ("goal-carmqzkt").
    text = json.dumps([{**item, "ref": "", "line": ""} for item in data["items"]])
    assert "Jordan" not in text and "4567" not in text and "Laptop" not in text
    assert "car" not in text.lower().replace("cad", "") and str(car.pk) not in text
    assert scanner.scan(data) == []
    tool = chat.TOOLS[[t["name"] for t in chat.TOOLS].index("get_goals_and_funds")]
    validate(tool["parameters"], {})
    assert "get_sinking_funds" not in [t["name"] for t in chat.TOOLS]


def test_an_answer_shows_the_names_the_ai_wasnt_told(ready, fake_llm, client):
    """Four goals were told apart by amount and date. The AI writes a stand-in, the app the name,
    and what's kept and sent on has only the stand-in."""
    goal = SinkingFund.objects.create(
        user=ready,
        kind=FundKind.GOAL,
        name="Jordan's <b>laptop</b>",
        target_amount="500.00",
        target_date=date(2027, 3, 31),
    )
    card = ready.account_set.get(type="credit_card")
    said = f"{refs.stand_in(goal)} is on track, and `{refs.ref(card)}` too. Not {{fund-abcdefgh}}."
    fake_llm.replies = [reply(said)]
    turn = ask(ready, "Am I on track for my goals?")
    assert turn.answer.content == said
    assert (
        turn.answer.shown == "Jordan's <b>laptop</b> is on track, and Visa too. Not a deleted fund."
    )
    client.force_login(ready)
    page = client.get(reverse("ai_chat_conversation", args=[turn.conversation.pk])).content.decode()
    assert "Jordan&#x27;s &lt;b&gt;laptop&lt;/b&gt; is on track" in page
    fake_llm.replies = [reply("Yes.")]
    ask(ready, "Really?", conversation=turn.conversation)
    assert "laptop" not in json.dumps(fake_llm.calls[-1][3].messages)


def test_a_stand_in_names_only_my_own_rows(alice, bob):
    theirs = banking.create_account(Actor.for_user(bob), name="Zenith", type="chequing")
    assert refs.with_names(alice, refs.stand_in(theirs)) == "a deleted account"
    assert (
        refs.with_names(alice, "fund-managers and goal-setting") == "fund-managers and goal-setting"
    )
    assert refs.with_names(bob, f"In {refs.stand_in(theirs)}: $5") == "In Zenith: $5"


def test_goals_and_funds_tool_without_any(alice):
    data, _ = chat.run_tool(alice, "get_goals_and_funds", {}, TODAY)
    assert "No savings goals or sinking funds" in data["error"]


def test_subscriptions_tool(alice):
    """Netflix confirmed ($18.99 monthly, was $16.99), a typed-only gym subscription with no
    charges (no merchant sent, flagged quiet), and a detected Venmo charge to a person (only the
    processor's name goes out)."""
    from apps.banking.models import Account
    from apps.planning.models import RecurringExpense
    from apps.transactions.models import Transaction

    visa = Account.objects.create(user=alice, name="Jordan's Visa 4567", type="credit_card")
    subs = Category.objects.get(user=alice, name="Subscriptions")
    for day, amount in ((date(2026, 8, 3), "-16.99"), (date(2026, 9, 3), "-16.99")):
        Transaction.objects.create(
            user=alice,
            account=visa,
            date=day,
            amount=amount,
            merchant_name="Netflix",
            category=subs,
            kind="expense",
        )
    Transaction.objects.create(
        user=alice,
        account=visa,
        date=date(2026, 10, 3),
        amount="-18.99",
        merchant_name="Netflix",
        category=subs,
        kind="expense",
    )
    for day in (date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 1)):
        Transaction.objects.create(
            user=alice,
            account=visa,
            date=day,
            amount="-40.00",
            merchant_name="Venmo Priya",
            raw_description="VENMO *PRIYA",
            kind="expense",
        )
    RecurringExpense.objects.create(
        user=alice,
        label="Jordan's TV",
        merchant="Netflix",
        amount="18.99",
        start_date=date(2026, 10, 3),
        is_subscription=True,
        category=subs,
    )
    RecurringExpense.objects.create(
        user=alice,
        label="Gym with Priya",
        merchant="Priya's gym",
        amount="30.00",
        frequency="quarterly",
        start_date=date(2026, 1, 10),
        is_subscription=True,
    )
    data, label = chat.run_tool(alice, "get_subscriptions", {}, TODAY)
    assert label == "Subscriptions"
    assert list(data) == [
        "answer",
        "monthly_total_cad",
        "yearly_total_cad",
        "subscriptions",
        "detected_not_confirmed",
        "note",
    ]
    assert data["answer"] == "2 subscriptions, $28.99 a month ($347.88 a year)."
    assert data["monthly_total_cad"] == "28.99"  # 18.99 + 30 / 3
    assert data["yearly_total_cad"] == "347.88"  # 18.99 x 12 + 30 x 4
    netflix, gym = data["subscriptions"]
    assert netflix == {
        "line": "Netflix: $18.99 a month, next on Nov 3. It went up from $16.99 to $18.99.",
        "merchant": "Netflix",
        "category": "Subscriptions",
        "monthly_cad": "18.99",
        "last_charge": "2026-10-03",
    }
    # Never charged: only the label they typed names it, so the app puts that in.
    assert gym["merchant"] is None
    ending = ": $30.00 every 3 months, next on Jan 10, 2027. No charge lately."
    assert gym["line"].startswith("{exp-") and gym["line"].endswith(ending)
    assert refs.with_names(alice, gym["line"]).startswith("Gym with")
    [detected] = recurring.audit(alice, TODAY).candidates
    assert data["detected_not_confirmed"] == [
        {
            "line": "Venmo: $40.00 a month, next on Nov 1. 3 charges so far.",
            "ref": refs.detected_ref(alice, detected.merchant_key),
            "merchant": "Venmo",
            "category": None,
            "last_charge": "2026-10-01",
            "likely_subscription": False,
        }
    ]
    sent = json.dumps(data)
    for secret in ("Jordan", "Priya", "4567", "Gym with"):
        assert secret not in sent
    tool = chat.TOOLS[[t["name"] for t in chat.TOOLS].index("get_subscriptions")]
    validate(tool["parameters"], {})


def test_subscriptions_tool_with_nothing_found(alice):
    data, _ = chat.run_tool(alice, "get_subscriptions", {}, TODAY)
    assert "No subscriptions yet" in data["error"]


def test_contribution_room_tool(alice):
    """A TFSA over its entered room and an RRSP with only a minimum, sent as totals: never an
    account's name or number, or the note on the entered room."""
    from apps.banking.models import Account
    from apps.planning.models import ContributionRoom
    from apps.transactions.models import Transaction

    tfsa = Account.objects.create(user=alice, name="Jordan's TFSA 4567", type="tfsa")
    rrsp = Account.objects.create(user=alice, name="Jordan's RRSP", type="rrsp")
    for where, day, amount in (
        (tfsa, date(2026, 2, 1), "7200.00"),
        (tfsa, date(2026, 5, 1), "-100.00"),
        (rrsp, date(2025, 4, 1), "1000.00"),
        (rrsp, date(2026, 4, 1), "500.00"),
    ):
        Transaction.objects.create(
            user=alice,
            account=where,
            date=day,
            amount=amount,
            merchant_name="Deposit",
            kind="income",
        )
    ContributionRoom.objects.create(
        user=alice, kind="tfsa", year=2026, room="7000.00", note="Jordan's My Account"
    )
    ContributionRoom.objects.create(user=alice, kind="rrsp", year=2025, room="4000.00")
    data, label = chat.run_tool(alice, "get_contribution_room", {}, TODAY)
    assert label == "Contribution room"
    assert list(data) == ["room", "note"]
    tfsa_room, rrsp_room = data["room"]
    assert list(tfsa_room)[:3] == ["account_type", "year", "left_cad"]
    assert tfsa_room == {
        "account_type": "TFSA",
        "year": 2026,
        "left_cad": "-200.00",
        "room_cad": "7000.00",
        "room_is": "entered from CRA by the user",
        "contributed_cad": "7200.00",
        "warning": (
            "Over your TFSA room by $200.00. CRA charges 1% a month on the excess until you "
            "withdraw it or new room covers it."
        ),
        "withdrawn_cad": "100.00",
    }
    assert rrsp_room == {
        "account_type": "RRSP",
        "year": 2026,
        "left_cad": "2500.00",
        "room_cad": "3000.00",
        "room_is": "at least this: last year's unused room (no CRA figure yet)",
        "contributed_cad": "500.00",
        "warning": None,
        "counts_contributions_from": "2026-03-02",
        "counts_contributions_to": "2027-03-01",
    }
    last_year, _ = chat.run_tool(alice, "get_contribution_room", {"year": 2025}, TODAY)
    assert [r["left_cad"] for r in last_year["room"]] == [None, "3000.00"]
    sent = json.dumps([data, last_year])
    for secret in ("Jordan", "4567", "My Account"):
        assert secret not in sent
    tool = chat.TOOLS[[t["name"] for t in chat.TOOLS].index("get_contribution_room")]
    validate(tool["parameters"], {})
    validate(tool["parameters"], {"year": 2025})
    with pytest.raises(chat.ToolInputError):
        chat.run_tool(alice, "get_contribution_room", {"year": 2040}, TODAY)


def test_contribution_room_tool_with_nothing_set_up(alice):
    data, _ = chat.run_tool(alice, "get_contribution_room", {}, TODAY)
    assert "No TFSA, FHSA or RRSP accounts" in data["error"]
