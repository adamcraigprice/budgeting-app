"""The transactions search box: what it understands (search.py)."""

from datetime import date
from decimal import Decimal

import pytest

from apps.banking.models import Account
from apps.transactions import search
from apps.transactions.models import Category, Transaction

TODAY = date(2026, 12, 23)  # a Wednesday


def labels(text):
    return [part.label for part in search.parse(text, TODAY).parts]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("over $50 in December", ["December 2026", "over $50"]),
        ("last month uncategorized", ["November 2026", "Uncategorized"]),
        ("this week", ["Dec 21, 2026 to Dec 27, 2026"]),
        ("last week", ["Dec 14, 2026 to Dec 20, 2026"]),
        ("last 30 days", ["Nov 24, 2026 to Dec 23, 2026"]),
        ("last 3 months", ["Oct 1, 2026 to Dec 23, 2026"]),
        ("yesterday", ["Dec 22, 2026"]),
        ("dec 3", ["Dec 3, 2026"]),
        ("Dec 25", ["Dec 25, 2025"]),  # hasn't come yet this year
        ("jan. 2025", ["January 2025"]),
        ("June 3, 2025", ["Jun 3, 2025"]),
        ("income 2025", ["2025", "Income"]),
        ("2026-11", ["November 2026"]),
        ("since Nov 1", ["since Nov 1, 2026"]),
        ("after november", ["since Dec 1, 2026"]),
        ("before 2026-12", ["up to Nov 30, 2026"]),
        ("until dec 5", ["up to Dec 5, 2026"]),
        ("from last month", ["November 2026"]),
        ("from Nov 1 to Nov 30", ["November 2026"]),
        ("nov 5 - nov 9", ["Nov 5, 2026 to Nov 9, 2026"]),
        ("between Oct and November", ["Oct 1, 2026 to Nov 30, 2026"]),
        ("Dec 1 to Dec 31", ["December 2026"]),  # still under way
        ("Nov 15 to Jan 5", ["Nov 15, 2026 to Jan 5, 2027"]),
        ("Nov 15, 2025 to Jan 5", ["Nov 15, 2025 to Jan 5, 2026"]),
        ("Dec 1 to today", ["Dec 1, 2026 to Dec 23, 2026"]),
        ("2026-11-30 to 2026-11-01", ["November 2026"]),
        ("2025 to 2026", ["Jan 1, 2025 to Dec 31, 2026"]),
        ("last month.", ["November 2026"]),
        ("over $50.", ["over $50"]),
        ("Dec 3rd", ["Dec 3, 2026"]),
        ("$20-$50", ["$20 to $50"]),
        ("between 50 and 20", ["$20 to $50"]),
        ("14.50", ["$14.50"]),
        ("at least $1,000.50", ["at least $1,000.50"]),
        (">100 < 200", ["over $100", "under $200"]),
        ("up to 20", ["at most $20"]),
        ("under 5 dollars", ["under $5"]),
        ("$20 CAD", ["$20"]),
        ("600 bucks", ["$600"]),
        ("between 20 and 50 dollars", ["$20 to $50"]),
        ('"May\'s 50"', ["“May's 50”"]),
    ],
)
def test_understands(text, expected):
    found = search.parse(text, TODAY)
    assert [part.label for part in found.parts] == expected
    assert found.words == []


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("tim hortons", ["tim", "hortons"]),
        ("7-Eleven", ["7-Eleven"]),
        ("Studio 54", ["Studio", "54"]),
        ("coffee at the Keg", ["coffee", "Keg"]),
        ("maybe marché", ["maybe", "marché"]),
        ("feb 30", ["feb", "30"]),  # no such day
        ("2026-13", ["2026-13"]),
        ("last 0 days", ["last", "0", "days"]),
        ("$9999999999999999", ["$9999999999999999"]),  # more than an amount can be
        ("after 9999-12-31", ["after", "9999-12-31"]),
        ("before 0001-01-01", ["before", "0001-01-01"]),
        ("ıncome expenſes", ["ıncome", "expenſes"]),  # letters that only look like ours
    ],
)
def test_the_rest_are_words(text, words):
    found = search.parse(text, TODAY)
    assert (found.words, found.parts) == (words, [])


def test_the_last_days_there_are_dont_break_it():
    assert labels("9999-02 to 9999-12") == ["February 9999", "December 9999"]


def test_nothing_typed_is_no_search():
    for text in (None, "", "   "):
        found = search.parse(text, TODAY)
        assert not found.parts and not found.words and found.text == ""


def test_a_part_can_be_taken_away():
    found = search.parse("coffee over $5 in december", TODAY)
    december, over = found.parts
    assert found.without(over) == "coffee in december"
    assert found.without(december) == "coffee over $5"


@pytest.fixture
def rows(alice, chequing):
    dining = Category.objects.get(user=alice, name="Dining")
    coffee = Category.objects.create(user=alice, name="Coffee", parent=dining)

    def add(merchant, amount, day, category=None, account=chequing):
        return Transaction.objects.create(
            user=alice,
            account=account,
            date=day,
            amount=Decimal(amount),
            currency="CAD",
            merchant_name=merchant,
            category=category,
            kind="expense" if Decimal(amount) < 0 else "income",
        )

    wallet = Account.objects.create(user=alice, name="Leather wallet", type="other")
    add("Tim Hortons", "-4.20", date(2026, 12, 3), coffee)
    add("Pizza Nova", "-50.00", date(2026, 11, 20), dining)
    add("May's Diner", "-20.00", date(2026, 12, 1), dining, wallet)
    add("Employer", "1200.00", date(2026, 12, 4))
    return Transaction.objects.for_user(alice)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", {"Tim Hortons", "Pizza Nova", "May's Diner", "Employer"}),
        ("over 50", {"Employer"}),
        ("under $999999999999.99", {"Tim Hortons", "Pizza Nova", "May's Diner", "Employer"}),
        ("at least 50", {"Employer", "Pizza Nova"}),
        ("under $20", {"Tim Hortons"}),
        ("at most $20", {"Tim Hortons", "May's Diner"}),
        ("$50", {"Pizza Nova"}),
        ("$20 to 50", {"Pizza Nova", "May's Diner"}),
        ("dining", {"Tim Hortons", "Pizza Nova", "May's Diner"}),  # a parent's too
        ("COFFEE", {"Tim Hortons"}),
        ("wallet", {"May's Diner"}),  # an account's name, which is encrypted
        ("dining december", {"Tim Hortons", "May's Diner"}),
        ("since dec 3", {"Tim Hortons", "Employer"}),
        ("from last month", {"Pizza Nova"}),
        ("Nov 1 to Nov 30", {"Pizza Nova"}),
        ("uncategorized", {"Employer"}),
        ("income", {"Employer"}),
        ("tim nova", set()),  # every word has to match
        ("50", {"Pizza Nova"}),  # in nobody's name, so it's an amount
        ("1,200", {"Employer"}),
        ("dining 20", {"May's Diner"}),
    ],
)
def test_finds(alice, rows, text, expected):
    accounts = Account.objects.for_user(alice)
    found = search.parse(text, TODAY).filter(rows, accounts)
    assert {row.merchant_name for row in found} == expected


def test_a_number_in_a_name_stays_a_word(alice, chequing, rows):
    Transaction.objects.create(
        user=alice,
        account=chequing,
        date=date(2026, 12, 5),
        amount=Decimal("-3.00"),
        currency="CAD",
        merchant_name="Studio 54",
        kind="expense",
    )
    amount, name = search.parse("50", TODAY), search.parse("54", TODAY)
    assert [row.merchant_name for row in amount.filter(rows.all())] == ["Pizza Nova"]
    assert ([part.label for part in amount.parts], amount.words) == (["$50"], [])
    assert amount.without(amount.parts[0]) == ""
    assert [row.merchant_name for row in name.filter(rows.all())] == ["Studio 54"]
    assert (name.parts, name.words) == ([], ["54"])


def test_exactly_finds_a_merchant_whose_name_reads_like_something_else(rows):
    found = search.parse(search.exactly("May's Diner"), TODAY).filter(rows)
    assert [row.merchant_name for row in found] == ["May's Diner"]
    assert labels(search.exactly('The "50" Club')) == ["“The 50 Club”"]
