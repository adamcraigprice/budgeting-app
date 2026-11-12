"""Opaque references (`ai.refs`) and the read tools that hand them out: get_plan_items (income
and recurring expenses with their labels, unless the scanner flags one) and get_categories.
Also the financial profile's cache following the plan's rows."""

import json
from datetime import date

import pytest

from apps.ai import chat, prompt_data, refs
from apps.ai.models import FinancialProfile
from apps.ai.schema import validate
from apps.budgets.models import FundKind, SinkingFund
from apps.core.audit import Actor
from apps.planning import services as planning_services
from apps.planning.models import IncomePeriod, RecurringExpense
from apps.transactions.models import Category, CategoryKind
from apps.users import services as user_services

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 24)


def make_income(user, **fields):
    values = {
        "label": "Co-op at Jordan Quinlan's firm",
        "kind": "coop",
        "amount": "10000.00",
        "basis": "gross",
        "frequency": "monthly",
        "start_date": date(2026, 9, 1),
        "end_date": date(2026, 12, 31),
    }
    return IncomePeriod.objects.create(user=user, **{**values, **fields})


def make_expense(user, **fields):
    values = {
        "label": "Rent to Priya Raman",
        "amount": "795.00",
        "frequency": "monthly",
        "start_date": date(2026, 1, 1),
        "category": Category.objects.get(user=user, name="Rent"),
    }
    return RecurringExpense.objects.create(user=user, **{**values, **fields})


# --- References ---


def test_a_ref_is_stable_letters_only_and_names_its_type(alice):
    income = make_income(alice)
    expense = make_expense(alice)
    category = Category.objects.get(user=alice, name="Dining")
    goal = SinkingFund.objects.create(
        user=alice, kind=FundKind.GOAL, name="Car", target_amount="100", target_date=TODAY
    )
    for obj, prefix in ((income, "inc"), (expense, "exp"), (category, "cat"), (goal, "goal")):
        ref = refs.ref(obj)
        assert ref == refs.ref(type(obj).objects.get(pk=obj.pk))
        head, letters = ref.split("-")
        assert head == prefix and len(letters) == refs.LENGTH
        assert set(letters) <= set(refs.ALPHABET)
    assert refs.find(alice, "income", refs.ref(income).upper()) == income
    assert refs.find(alice, "expense", f"  {refs.ref(expense)} ") == expense
    assert refs.find(alice, "category", refs.ref(category)) == category


def test_a_ref_finds_only_my_own_rows_of_its_type(alice, bob):
    mine, theirs = make_income(alice), make_income(bob)
    expense = make_expense(alice)
    assert refs.ref(mine) != refs.ref(theirs)
    assert refs.find(alice, "income", refs.ref(theirs)) is None
    assert refs.find(bob, "income", refs.ref(mine)) is None
    # Another type's ref, an id, nonsense and nothing never match.
    for value in (refs.ref(expense), str(mine.pk), "inc-nope", "inc-abcdefghj", "", None):
        assert refs.find(alice, "income", value) is None


def test_an_archived_category_or_goal_has_no_ref_that_finds_it(alice):
    category = Category.objects.get(user=alice, name="Dining")
    ref = refs.ref(category)
    Category.objects.filter(pk=category.pk).update(archived=True)
    assert refs.ref(Category.objects.get(pk=category.pk)) == ref
    assert refs.find(alice, "category", ref) is None


def test_find_can_narrow_the_rows(alice):
    expense = make_expense(alice)
    ref = refs.ref(expense)
    assert refs.find(alice, "expense", ref, RecurringExpense.objects.filter(pk=expense.pk))
    assert refs.find(alice, "expense", ref, RecurringExpense.objects.none()) is None


# --- get_plan_items ---


def test_plan_items_tool(alice):
    income = make_income(alice)
    rent = make_expense(alice)
    phone = make_expense(
        alice,
        label="Phone, bills to jordan.q@example.com",
        amount="45.00",
        start_date=date(2027, 1, 1),
        category=None,
        is_subscription=True,
    )
    make_income(alice, label="Old job", start_date=date(2025, 1, 1), end_date=date(2025, 6, 30))
    data, label = chat.run_tool(alice, "get_plan_items", {}, TODAY)
    assert label == "Income and planned expenses"
    assert list(data) == [
        "income",
        "recurring_expenses",
        "ended_not_shown",
        "more_not_shown",
        "note",
    ]
    assert data["income"] == [
        {
            "ref": refs.ref(income),
            "label": "Co-op at Jordan Quinlan's firm",
            "kind": "coop",
            "amount_cad": "10000.00",
            "basis": "gross",
            "frequency": "monthly",
            "monthly_cad": "10000.00",
            "start_date": "2026-09-01",
            "end_date": "2026-12-31",
            "status": "active",
        }
    ]
    assert data["recurring_expenses"] == [
        {
            "ref": refs.ref(rent),
            "label": "Rent to Priya Raman",
            "amount_cad": "795.00",
            "frequency": "monthly",
            "monthly_cad": "795.00",
            "start_date": "2026-01-01",
            "end_date": None,
            "status": "active",
            "category": "Rent",
            "subscription": False,
        },
        {
            "ref": refs.ref(phone),
            # The scanner flags the email, so the label isn't sent at all.
            "label": None,
            "amount_cad": "45.00",
            "frequency": "monthly",
            "monthly_cad": "45.00",
            "start_date": "2027-01-01",
            "end_date": None,
            "status": "upcoming",
            "category": None,
            "subscription": True,
        },
    ]
    assert data["ended_not_shown"] == {"income": 1, "recurring_expenses": 0}
    text = json.dumps(data)
    for hidden in ("example.com", "Phone", "Old job"):
        assert hidden not in text
    # The refs it gives find the rows.
    assert refs.find(alice, "income", data["income"][0]["ref"]) == income


def test_plan_items_tool_without_any(alice, bob):
    make_income(bob)
    data, _ = chat.run_tool(alice, "get_plan_items", {}, TODAY)
    assert "No income or recurring expenses" in data["error"]


def test_plan_items_lists_at_most_its_cap(alice, monkeypatch):
    monkeypatch.setattr(prompt_data, "MAX_PLAN_ITEMS", 2)
    for amount in ("1.00", "2.00", "3.00"):
        make_expense(alice, amount=amount)
    data = prompt_data.plan_items(alice, TODAY)
    assert [e["amount_cad"] for e in data["recurring_expenses"]] == ["1.00", "2.00"]
    assert data["more_not_shown"] == {"income": 0, "recurring_expenses": 1}


# --- get_categories ---


def test_categories_tool(alice, bob):
    dining = Category.objects.get(user=alice, name="Dining")
    takeout = Category.objects.create(
        user=alice, name="Takeout", kind=CategoryKind.EXPENSE, parent=dining
    )
    Category.objects.create(user=alice, name="Old", kind=CategoryKind.EXPENSE, archived=True)
    Category.objects.create(user=bob, name="Bobs", kind=CategoryKind.EXPENSE)
    data, label = chat.run_tool(alice, "get_categories", {}, TODAY)
    assert label == "Categories"
    assert list(data) == ["categories", "more_not_shown", "archived_not_shown"]
    names = [c["name"] for c in data["categories"]]
    assert names.index("Takeout") == names.index("Dining") + 1
    assert "Old" not in names and "Bobs" not in names
    entry = data["categories"][names.index("Takeout")]
    assert entry == {
        "ref": refs.ref(takeout),
        "name": "Takeout",
        "kind": "expense",
        "parent": "Dining",
    }
    assert list(data["categories"][0]) == ["ref", "name", "kind", "parent"]
    assert data["archived_not_shown"] == 1 and data["more_not_shown"] == 0


def test_categories_tool_without_any(alice):
    Category.objects.filter(user=alice).delete()
    data, _ = chat.run_tool(alice, "get_categories", {}, TODAY)
    assert "No categories yet" in data["error"]


def test_the_new_read_tools_take_no_arguments():
    for name in ("get_plan_items", "get_categories"):
        tool = next(t for t in chat.TOOLS if t["name"] == name)
        validate(tool["parameters"], {})
        assert tool["parameters"]["properties"] == {}


# --- The profile cache follows the plan ---


@pytest.mark.parametrize(
    "change",
    [
        lambda user: make_income(user),
        lambda user: make_expense(user),
        lambda user: SinkingFund.objects.create(
            user=user, name="Trip", target_amount="100", target_date=TODAY
        ),
        lambda user: planning_services.create_term(
            Actor.for_user(user),
            kind="school",
            name="Fall",
            start_date=date(2026, 9, 1),
            end_date=date(2026, 12, 20),
        ),
        lambda user: user_services.set_term_mode(Actor.for_user(user), True),
    ],
)
def test_the_profile_is_rebuilt_when_the_plan_changes(alice, change):
    chat.profile_for(alice, TODAY)
    before = FinancialProfile.objects.get(user=alice).fingerprint
    change(alice)
    chat.profile_for(alice, TODAY)
    assert FinancialProfile.objects.get(user=alice).fingerprint != before
