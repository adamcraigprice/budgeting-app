import itertools
import random
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.banking import services as banking
from apps.core.audit import Actor
from apps.imports.cleaning import clean_merchant
from apps.transactions import services, transfers
from apps.transactions.labels import counterparty_hash
from apps.transactions.models import (
    CategorySource,
    Transaction,
    TransactionSource,
    TransferDismissal,
)

from .conftest import add, category

ME = "INTERAC E-TRANSFER SENT ALEX EXAMPLE"
TO_ME = "INTERAC E-TRANSFER RECEIVED ALEX EXAMPLE"
TODAY = date(2026, 10, 31)


@pytest.fixture
def actor(alice):
    return Actor.for_user(alice)


@pytest.fixture
def bmo(actor):
    return banking.create_account(
        actor, name="Everyday", type="chequing", institution_name="Bank of Montreal"
    )


@pytest.fixture
def cibc(actor):
    return banking.create_account(actor, name="Smart", type="chequing", institution_name="CIBC")


def bank_row(account, amount, day, text, merchant=None, when=None, **fields):
    """A saved row as an import or a sync leaves it, with the bank's text."""
    amount = Decimal(amount)
    return Transaction.objects.create(
        user=account.user,
        account=account,
        currency=account.currency,
        date=when or date(2026, 10, day),
        amount=amount,
        merchant_name=merchant or clean_merchant(text, amount),
        raw_description=text,
        counterparty_hash=counterparty_hash(text),
        kind=services.kind_for(amount, fields.get("category")),
        source=TransactionSource.IMPORT,
        **fields,
    )


def found(user):
    return [(pair.out, pair.into) for pair in transfers.possible(user, TODAY)]


# --- What's found ---


def test_an_e_transfer_from_one_account_to_the_other_is_found(alice, bmo, cibc):
    out = bank_row(bmo, "-500.00", 4, ME)
    into = bank_row(cibc, "500.00", 4, TO_ME)
    bank_row(bmo, "-12.50", 4, "PIZZA NOVA 1234 TOR")
    assert found(alice) == [(out, into)]


def test_the_halves_can_be_days_apart_but_not_six(alice, bmo, cibc):
    out = bank_row(bmo, "-500.00", 4, ME)
    bank_row(cibc, "500.00", 10, TO_ME)
    assert found(alice) == []
    into = bank_row(cibc, "500.00", 9, TO_ME)
    assert found(alice) == [(out, into)]


def test_same_day_amounts_the_bank_says_nothing_about_are_found(alice, bmo, cibc):
    """The user's own words: "it can see a -500 and + 500 same day different accounts"."""
    out = bank_row(bmo, "-500.00", 4, "MB-CASH ADVANCE")
    into = bank_row(cibc, "500.00", 4, "BRANCH TRANSACTION")
    assert found(alice) == [(out, into)]
    Transaction.objects.filter(pk=into.pk).update(date=date(2026, 10, 6))
    assert found(alice) == []  # days apart, with nothing else to go on


def test_a_purchase_and_an_unrelated_refund_arent_a_transfer(alice, bmo, visa):
    bank_row(bmo, "-20.00", 4, "PIZZA NOVA", category=category(alice, "Dining"))
    bank_row(visa, "20.00", 4, "AMAZON REFUND")
    bank_row(bmo, "-2000.00", 4, ME)
    bank_row(visa, "2000.00", 4, "ACME PAYROLL")
    assert found(alice) == []


def test_one_account_other_currencies_and_other_people_never_pair(alice, bob, actor, bmo):
    usd = banking.create_account(actor, name="USD", type="savings", currency="USD")
    theirs = banking.create_account(Actor.for_user(bob), name="Theirs", type="chequing")
    bank_row(bmo, "-500.00", 4, ME)
    bank_row(bmo, "500.00", 4, TO_ME)
    bank_row(usd, "500.00", 4, TO_ME)
    bank_row(theirs, "500.00", 4, TO_ME)
    assert found(alice) == found(bob) == []


def test_what_the_user_categorized_is_left_alone(alice, actor, bmo, cibc):
    out = bank_row(bmo, "-500.00", 4, ME)
    bank_row(cibc, "500.00", 4, TO_ME)
    services.recategorize(actor, out, category(alice, "Rent"))
    assert found(alice) == []


def test_a_rule_for_every_e_transfer_doesnt_hide_this_one(alice, bmo, cibc):
    """Accepting "Pay" once for "E-transfer (received)" used to settle every later one."""
    out = bank_row(bmo, "-500.00", 4, ME)
    into = bank_row(
        cibc,
        "500.00",
        4,
        TO_ME,
        category=category(alice, "Pay"),
        category_source=CategorySource.LEARNED,
    )
    assert found(alice) == [(out, into)]


def test_the_same_person_beats_a_closer_date(alice, bmo, cibc, visa):
    out = bank_row(bmo, "-500.00", 4, ME)
    bank_row(visa, "500.00", 4, "PAYMENT RECEIVED")
    into = bank_row(cibc, "500.00", 6, TO_ME)
    assert found(alice) == [(out, into)]


def test_a_real_tie_is_left_to_the_user(alice, bmo, cibc, visa):
    bank_row(bmo, "-500.00", 4, "TRANSFER")
    bank_row(cibc, "500.00", 4, "DEPOSIT")
    bank_row(visa, "500.00", 4, "PAYMENT RECEIVED")
    assert found(alice) == []


def test_the_same_amount_twice_in_a_day_is_two_transfers(alice, bmo, cibc):
    for _ in range(2):
        bank_row(bmo, "-500.00", 4, ME)
        bank_row(cibc, "500.00", 4, TO_ME)
    pairs = found(alice)
    assert len(pairs) == 2
    assert len({row for pair in pairs for row in pair}) == 4


def test_weekly_transfers_pair_forward_in_time(alice, bmo, cibc):
    first, second = (bank_row(bmo, "-100.00", day, ME) for day in (1, 5))
    arrived, later = (bank_row(cibc, "100.00", day, TO_ME) for day in (3, 7))
    assert sorted(found(alice), key=lambda pair: pair[0].date) == [
        (first, arrived),
        (second, later),
    ]


def test_only_rows_close_enough_are_read(monkeypatch, alice, bmo, cibc):
    for week in range(12):
        left = TODAY - timedelta(weeks=week + 1)
        bank_row(bmo, "-50.00", 0, "INTERNET TRANSFER", when=left)
        bank_row(cibc, "50.00", 0, "INTERNET TRANSFER", when=left + timedelta(days=1))
    read = []
    look = transfers._look
    monkeypatch.setattr(transfers, "_look", lambda row, asked=False: read.append(row) or look(row))
    assert len(found(alice)) == 12
    assert len(read) == 2 * 12  # not 2 * 12 * 12


@pytest.mark.parametrize("asked", [False, True])
@pytest.mark.parametrize("seed", range(6))
def test_looking_nearby_first_finds_the_same_pairs(monkeypatch, seed, asked):
    """Against reading every two rows with one amount, whatever their dates."""
    rows = random_rows(random.Random(seed))
    dismissed = {(rows[i].pk, rows[i + 1].pk) for i in range(0, len(rows) - 1, 5)}

    def pairs():
        unclear = []
        found = transfers._matches(rows, dismissed, asked=asked, unclear=unclear)
        return [pair.ids for pair in found], [pair.ids for pair in unclear]

    def score(out, into, asked=False):
        evidence = transfers._evidence(out, into, asked)
        gap = (into.date - out.date).days
        if out.account_id == into.account_id or abs(gap) > transfers.TRANSFER_DAYS or not evidence:
            return None
        return -evidence, gap * 2 if gap >= 0 else -gap * 2 + 1

    quick = pairs()
    monkeypatch.setattr(transfers, "_near", itertools.product)
    monkeypatch.setattr(transfers, "_score", score)
    assert quick == pairs()
    assert quick[0] and quick[1]


def random_rows(rng):
    """300 unsaved rows of three amounts in three accounts over two months, oldest first."""
    names = ["Transfer to savings", "Tim Hortons", "Payroll", "E-transfer (sent)"]
    accounts, categories = [uuid.uuid4() for _ in range(3)], [None, None, uuid.uuid4()]
    rows = [
        Transaction(
            account_id=rng.choice(accounts),
            date=date(2026, 9, 1) + timedelta(days=rng.randrange(60)),
            amount=Decimal(rng.choice([20, 50, 100]) * rng.choice([1, -1])),
            merchant_name=rng.choice(names),
            category_id=rng.choice(categories),
            counterparty_hash=rng.choice(["", "", "", "sam"]),
        )
        for _ in range(300)
    ]
    return sorted(rows, key=lambda row: row.date)


def test_two_halves_already_marked_arent_asked_about(alice, bmo, cibc):
    move = category(alice, "Transfer")
    bank_row(bmo, "-500.00", 4, "TRANSFER", category=move)
    bank_row(cibc, "500.00", 4, "DEPOSIT", category=move)
    assert found(alice) == []


def test_old_rows_are_out_of_reach(alice, bmo, cibc):
    old = TODAY - timedelta(days=transfers.LOOKBACK_DAYS + 1)
    bank_row(bmo, "-500.00", 0, ME, when=old)
    bank_row(cibc, "500.00", 0, TO_ME, when=old)
    assert found(alice) == []


# --- Marking, saying no, and what it teaches ---


def test_marking_takes_both_halves_out_of_spending_and_income(alice, actor, bmo, cibc):
    out, into = bank_row(bmo, "-500.00", 4, ME), bank_row(cibc, "500.00", 4, TO_ME)
    assert transfers.mark(actor, transfers.possible(alice, TODAY)) == 1
    out.refresh_from_db()
    into.refresh_from_db()
    assert (out.transfer_pair, into.transfer_pair) == (into, out)
    assert out.kind == into.kind == "transfer"
    assert found(alice) == []


def test_the_next_transfer_with_the_same_sides_is_linked_by_itself(alice, actor, bmo, cibc):
    bank_row(bmo, "-500.00", 4, ME)
    bank_row(cibc, "500.00", 4, TO_ME)
    assert transfers.link_sure(actor, alice, TODAY) == 0  # never seen before: the user says
    transfers.mark(actor, transfers.possible(alice, TODAY))
    out, into = bank_row(bmo, "-80.00", 11, ME), bank_row(cibc, "80.00", 12, TO_ME)
    jane = bank_row(bmo, "-60.00", 11, "INTERAC E-TRANSFER SENT JANE EXAMPLE")
    paid_back = bank_row(cibc, "60.00", 12, "INTERAC E-TRANSFER RECEIVED JANE EXAMPLE")
    assert transfers.link_sure(actor, alice, TODAY) == 1
    out.refresh_from_db()
    assert (out.transfer_pair, out.category_source) == (into, CategorySource.RULE)
    assert found(alice) == [(jane, paid_back)]


def test_a_no_is_remembered_and_unteaches(alice, actor, bmo, cibc):
    first = bank_row(bmo, "-500.00", 4, ME)
    bank_row(cibc, "500.00", 4, TO_ME)
    transfers.mark(actor, transfers.possible(alice, TODAY))
    first.refresh_from_db()
    services.unmark_transfer(actor, first)
    assert found(alice) == []  # not offered straight back
    bank_row(bmo, "-80.00", 11, ME)
    bank_row(cibc, "80.00", 11, TO_ME)
    assert transfers.link_sure(actor, alice, TODAY) == 0


def test_two_transfers_the_rules_already_know_are_linked(alice, actor, bmo, visa):
    move = category(alice, "Transfer")
    out = bank_row(bmo, "-90.00", 4, "MASTERCARD PAYMENT", category=move)
    into = bank_row(visa, "90.00", 5, "PAYMENT RECEIVED", category=move)
    assert transfers.link_sure(actor, alice, TODAY) == 1
    out.refresh_from_db()
    assert out.transfer_pair == into


def test_marking_by_hand_forgets_the_no(alice, actor, bmo, cibc):
    out, into = bank_row(bmo, "-500.00", 4, ME), bank_row(cibc, "500.00", 4, TO_ME)
    services.dismiss_transfer(actor, into, out)
    services.dismiss_transfer(actor, out, into)
    dismissal = TransferDismissal.objects.get()
    assert (dismissal.money_out, dismissal.money_in) == (out, into)
    services.mark_transfer(actor, out, into)
    assert not TransferDismissal.objects.exists()


def test_a_dismissal_is_between_the_users_own_rows(alice, bob, bmo):
    theirs = banking.create_account(Actor.for_user(bob), name="Theirs", type="chequing")
    row = TransferDismissal(
        user=alice,
        money_out=bank_row(bmo, "-5.00", 1, ME),
        money_in=bank_row(theirs, "5.00", 1, TO_ME),
    )
    with pytest.raises(ValidationError):
        row.clean()


# --- The page ---


@pytest.fixture
def this_month(bmo, cibc):
    """Two transfers, today."""
    today = timezone.localdate()
    return [
        (
            bank_row(bmo, f"-{amount}", 0, ME, when=today),
            bank_row(cibc, amount, 0, TO_ME, when=today),
        )
        for amount in ("500.00", "80.00")
    ]


def keys(user):
    return [pair.key for pair in transfers.possible(user)]


def test_mark_all_marks_what_was_shown(client, alice, this_month):
    client.force_login(alice)
    url = reverse("transfer_list")
    page = client.get(url).content.decode()
    assert "Everyday" in page and "Smart" in page and "Mark all 2 as transfers" in page
    shown = keys(alice)[:1]
    response = client.post(url, {"mark": "all", "pair": shown}, follow=True)
    assert "1 transfer marked" in response.content.decode()
    assert len(keys(alice)) == 1


def test_mark_one_and_dismiss_one(client, alice, this_month):
    client.force_login(alice)
    url = reverse("transfer_list")
    first, second = keys(alice)
    client.post(url, {"mark": first, "pair": [first, second]})
    assert keys(alice) == [second]
    response = client.post(url, {"dismiss": second, "pair": [second]}, follow=True)
    assert "suggest those two again" in response.content.decode()
    assert keys(alice) == []
    assert Transaction.objects.filter(transfer_pair__isnull=False).count() == 2


def test_nobody_elses_pair_can_be_marked(client, alice, bob, this_month):
    key = keys(alice)[0]
    client.force_login(bob)
    url = reverse("transfer_list")
    assert "Everyday" not in client.get(url).content.decode()
    for data in ({"mark": key}, {"mark": "all", "pair": [key]}, {"dismiss": key}, {}):
        assert "waiting any more" in client.post(url, data, follow=True).content.decode()
    assert len(keys(alice)) == 2


def test_the_places_that_point_at_it(client, alice, this_month):
    client.force_login(alice)
    url = reverse("transfer_list")
    out, into = this_month[0]
    assert "2 amounts look moved between your own accounts." in (
        client.get(reverse("home")).content.decode()
    )
    assert "Possible transfers (2)" in client.get(reverse("transaction_list")).content.decode()
    assert url in client.get(reverse("ai_suggestions")).content.decode()
    detail = client.get(out.get_absolute_url()).content.decode()
    assert "Did you move this between your own accounts?" in detail
    key = f"{out.pk}.{into.pk}"
    response = client.post(url, {"mark": key, "next": out.get_absolute_url()})
    assert response.url == out.get_absolute_url()
    assert "Did you move this" not in client.get(out.get_absolute_url()).content.decode()


def test_nothing_waiting_says_so(client, alice, bmo):
    add(alice, bmo)
    client.force_login(alice)
    assert "Nothing to check." in client.get(reverse("transfer_list")).content.decode()
    assert "Possible transfers" not in client.get(reverse("transaction_list")).content.decode()
