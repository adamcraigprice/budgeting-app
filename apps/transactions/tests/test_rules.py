from decimal import Decimal

import pytest

from apps.core.audit import Actor
from apps.transactions import services
from apps.transactions.rules import EXACT, LOW_CONFIDENCE, PARTIAL, Categorizer

from .conftest import category


def suggest(user, merchant, amount="-10"):
    return Categorizer(user).suggest(merchant, Decimal(amount))


def test_an_exact_learned_rule_is_sure(alice):
    dining = category(alice, "Dining")
    services.learn_rule(Actor.for_user(alice), alice, "Pizza Nova", dining)
    suggestion = suggest(alice, "PIZZA  nova")
    assert (suggestion.category, suggestion.source, suggestion.confidence) == (
        dining,
        "learned",
        EXACT,
    )
    assert not suggestion.is_low_confidence


@pytest.mark.parametrize("merchant", ["Pizza Nova Express", "Pizza"])
def test_a_learned_rule_matches_a_similar_name_with_low_confidence(alice, merchant):
    dining = category(alice, "Dining")
    services.learn_rule(Actor.for_user(alice), alice, "Pizza Nova", dining)
    suggestion = suggest(alice, merchant)
    assert (suggestion.category, suggestion.source, suggestion.confidence) == (
        dining,
        "learned",
        PARTIAL,
    )
    assert suggestion.is_low_confidence


def test_partial_matches_need_whole_words_and_a_long_enough_rule(alice):
    actor = Actor.for_user(alice)
    services.learn_rule(actor, alice, "Kensington Deli", category(alice, "Dining"))
    services.learn_rule(actor, alice, "Bar", category(alice, "Entertainment"))
    assert suggest(alice, "Kensington Delicatessen") is None
    assert suggest(alice, "Bar Raval") is None


def test_the_longest_partial_match_wins(alice):
    actor = Actor.for_user(alice)
    services.learn_rule(actor, alice, "Amazon", category(alice, "Shopping"))
    services.learn_rule(actor, alice, "Amazon Prime", category(alice, "Subscriptions"))
    assert suggest(alice, "Amazon Prime Video").category == category(alice, "Subscriptions")


@pytest.mark.parametrize(
    ("merchant", "amount", "expected"),
    [
        ("Loblaws", "-12.34", "Groceries"),
        ("Tim Hortons", "-2.10", "Dining"),
        ("Uber Eats", "-30", "Dining"),
        ("Uber Trip", "-15", "Transit"),
        ("Taco Bell", "-9", "Dining"),
        ("Bell Canada", "-80", "Phone & internet"),
        ("Netflix.com", "-16.99", "Subscriptions"),
        ("Payroll Deposit Acme Corp", "2345.10", "Pay"),
        ("Interest earned", "1.23", "Interest & dividends"),
        ("Interest charge", "-4.56", "Fees & interest"),
        ("Service fee", "-0.50", "Fees & interest"),
        ("Presto Fare", "-3.30", "Transit"),
        ("Best Buy", "20", "Shopping"),  # a refund stays in its spending category
    ],
)
def test_built_in_rules(alice, merchant, amount, expected):
    suggestion = suggest(alice, merchant, amount)
    assert (suggestion.category, suggestion.source, suggestion.confidence) == (
        category(alice, expected),
        "rule",
        Decimal("0.70"),
    )
    assert suggestion.confidence < LOW_CONFIDENCE


@pytest.mark.parametrize(
    ("merchant", "amount"),
    [
        ("Coffeehouse", "-5"),  # "coffee" only as a whole word
        ("Feeder Supply", "-5"),  # not "fee"
        ("Payroll Deposit", "-100"),  # pay only comes in
        ("Netflix", "15"),  # a subscription rule only for money out
        ("Acme Hardware", "-5"),
        ("", "-5"),
    ],
)
def test_built_in_rules_need_whole_words_and_the_right_direction(alice, merchant, amount):
    assert suggest(alice, merchant, amount) is None


@pytest.mark.parametrize(
    "merchant, amount",
    [
        ("Wealthsimple Cash Transfer", "600.00"),
        ("Tangerine Transfer", "-50.00"),
        ("Transfer out to chequing", "-600.00"),
        ("Online Transfer from Savings", "20.00"),
    ],
)
def test_a_banks_own_transfer_isnt_income_or_spending(alice, merchant, amount):
    assert str(Categorizer(alice).suggest(merchant, Decimal(amount)).category) == "Transfer"


@pytest.mark.parametrize(
    "merchant",
    ["BMO Wire Transfer Fee", "E-transfer (received)", "Transfer (sent)", "Tangerine", "Transfer"],
)
def test_fees_people_and_bare_names_arent_your_own_transfers(alice, merchant):
    found = Categorizer(alice).suggest(merchant, Decimal("-15.00"))
    assert found is None or str(found.category) != "Transfer"


def test_learned_rules_beat_built_in_ones(alice):
    services.learn_rule(Actor.for_user(alice), alice, "Loblaws", category(alice, "Shopping"))
    assert suggest(alice, "Loblaws").category == category(alice, "Shopping")


def test_built_in_rules_skip_renamed_archived_or_changed_categories(alice):
    actor = Actor.for_user(alice)
    services.update_category(actor, category(alice, "Groceries"), name="Food")
    services.set_category_archived(actor, category(alice, "Dining"), True)
    services.update_category(actor, category(alice, "Pay"), kind="expense")
    assert suggest(alice, "Loblaws") is None
    assert suggest(alice, "Tim Hortons") is None
    assert suggest(alice, "Payroll", "100") is None


def test_built_in_rules_find_a_recreated_category_by_name(alice):
    actor = Actor.for_user(alice)
    services.delete_category(actor, category(alice, "Groceries"))
    groceries = services.create_category(actor, user=alice, name="groceries", kind="expense")
    assert suggest(alice, "Loblaws").category == groceries


def test_another_users_rules_and_categories_are_never_used(alice, bob):
    services.learn_rule(Actor.for_user(bob), bob, "Kensington Deli", category(bob, "Dining"))
    assert suggest(alice, "Kensington Deli") is None
    assert suggest(alice, "Loblaws").category.user == alice
