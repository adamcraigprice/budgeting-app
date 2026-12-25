"""Closing balances on the review (balances.py) and what an import changed (recap.py)."""

from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.banking import services as banking
from apps.banking.models import BalanceSnapshot, Source
from apps.budgets import services as budgets
from apps.core.audit import Actor
from apps.imports import balances, intake, recap, services
from apps.imports.coverage import coverage
from apps.imports.models import BatchStatus, ImportBatch
from apps.transactions.models import Category, Transaction, TransactionKind

from .conftest import fixture_bytes

OCT = date(2026, 10, 1)


@pytest.fixture
def actor(alice):
    return Actor.for_user(alice)


@pytest.fixture
def client_alice(client, alice):
    client.force_login(alice)
    return client


@pytest.fixture
def card(actor, alice):
    return banking.create_account(actor, user=alice, name="Visa", type="credit_card")


@pytest.fixture
def stated(actor, card):
    """A QFX that says $844.67 was owed on Oct 15."""
    return services.create_batch(actor, card, fixture_bytes("cibc_visa.qfx"))


@pytest.fixture
def silent(actor, chequing, bmo_bank_csv):
    """A BMO CSV, which has no balance."""
    return services.create_batch(actor, chequing, bmo_bank_csv)


def offers(group):
    batches = list(group.pending_batches())
    rows = [row for batch in batches for row in batch.rows.all()]
    return balances.offers(batches, rows)


def review(batch, **extra):
    data = {}
    for row in batch.rows.all():
        data[f"include_{row.pk}"] = "on"
        data[f"category_{row.pk}"] = str(row.category_id or "")
    offer = offers(batch.group).get(batch.pk)
    if offer and offer.ticked:
        data[f"save_balance_{batch.pk}"] = "on"
    if offer:
        data[f"balance_{batch.pk}"] = "" if offer.amount is None else str(offer.amount)
    return {**data, **extra}


def untouched(client, group):
    """What the review posts when nothing on it is changed."""
    form = client.get(group.get_absolute_url()).context["form"]
    starts = {name: form[name].initial for name in form.fields}
    return {name: "on" if start is True else start for name, start in starts.items() if start}


# --- What the review offers ---------------------------------------------------------------------


def test_offers_the_balance_the_file_states(stated):
    offer = offers(stated.group)[stated.pk]
    assert (offer.amount, offer.date, offer.counted) == (
        Decimal("844.67"),
        date(2026, 10, 15),
        False,
    )
    assert offer.ticked


def test_counts_forward_when_the_file_is_silent(actor, silent):
    account = silent.account
    banking.record_balance(actor, account, date(2026, 9, 1), Decimal("1000.00"))
    offer = offers(silent.group)[silent.pk]
    moved = sum(row.amount for row in silent.rows.all())
    assert offer.counted and offer.ticked
    assert offer.amount == Decimal("1000.00") + moved
    assert offer.date == silent.last_date
    assert offer.previous == Decimal("1000.00")


def test_a_payment_lowers_what_is_owed_when_counting(actor, card):
    banking.record_balance(actor, card, date(2026, 9, 1), Decimal("200.00"))
    amount, since = balances.counted(card, date(2026, 10, 1), Decimal("50.00"))
    assert (amount, since) == (Decimal("150.00"), date(2026, 9, 1))


def test_nothing_to_count_from_leaves_the_box_empty(silent):
    offer = offers(silent.group)[silent.pk]
    assert offer.amount is None and not offer.ticked


def test_no_offer_once_a_later_balance_is_known(actor, silent):
    banking.record_balance(actor, silent.account, date(2027, 1, 1), Decimal("5.00"))
    assert offers(silent.group) == {}


def test_no_offer_when_the_balance_is_already_right(actor, card, stated):
    banking.record_balance(actor, card, date(2026, 10, 15), Decimal("844.67"))
    assert offers(stated.group) == {}


def test_an_older_balance_says_the_newer_one_still_counts(client_alice, actor, card, stated):
    banking.record_balance(actor, card, date(2026, 10, 20), Decimal("90.00"))
    offer = offers(stated.group)[stated.pk]
    assert offer.ticked and "newer balance from Oct 20, which still counts today" in offer.note
    client_alice.post(stated.group.get_absolute_url(), review(stated))
    page = client_alice.get(stated.group.get_absolute_url()).content.decode()
    assert "Your newer balance from Oct 20 still counts today" in page


def test_a_different_balance_that_day_is_only_replaced_when_ticked(actor, card, stated):
    banking.record_balance(actor, card, date(2026, 10, 15), Decimal("800.00"))
    offer = offers(stated.group)[stated.pk]
    assert not offer.ticked and offer.previous == Decimal("800.00")


# --- Confirming and undoing ---------------------------------------------------------------------


def test_import_saves_the_balance_and_undo_takes_it_back(client_alice, stated):
    page = client_alice.post(stated.group.get_absolute_url(), review(stated), follow=True)
    assert b"Updated 1 balance." in page.content
    snapshot = BalanceSnapshot.objects.get(account=stated.account)
    assert (snapshot.balance, snapshot.source) == (Decimal("844.67"), Source.MANUAL)
    assert b"<strong>$844.67</strong> owed on Oct 15" in page.content

    client_alice.post(reverse("import_undo", kwargs={"pk": stated.pk}))
    assert not BalanceSnapshot.objects.filter(account=stated.account).exists()
    assert not Transaction.objects.exists()


def test_undo_keeps_a_balance_changed_since(actor, stated):
    services.confirm_group(actor, stated.group, closing={stated.pk: Decimal("844.67")})
    banking.record_balance(actor, stated.account, date(2026, 10, 15), Decimal("900.00"))
    services.undo_batch(actor, ImportBatch.objects.get(pk=stated.pk))
    assert BalanceSnapshot.objects.get(account=stated.account).balance == Decimal("900.00")


def test_unticked_balance_is_not_saved(client_alice, stated):
    data = review(stated)
    del data[f"save_balance_{stated.pk}"]
    client_alice.post(stated.group.get_absolute_url(), data)
    assert not BalanceSnapshot.objects.exists()


@pytest.fixture
def other_card(actor, alice):
    return banking.create_account(actor, user=alice, name="Two", type="credit_card")


@pytest.fixture
def elsewhere(actor, stated, other_card):
    """The QFX again, for another card, after the first import of it."""
    services.confirm_group(actor, stated.group, closing={stated.pk: stated.closing_balance})
    return services.create_batch(actor, other_card, fixture_bytes("cibc_visa.qfx"))


def test_a_file_already_in_another_account_changes_nothing_here(
    client_alice, alice, elsewhere, other_card
):
    url = elsewhere.group.get_absolute_url()
    assert b"so its rows and its balance start unticked" in client_alice.get(url).content
    page = client_alice.post(url, untouched(client_alice, elsewhere.group), follow=True)
    assert b"Nothing new to import." in page.content
    other_card.refresh_from_db()
    assert not other_card.balances.exists()
    assert not other_card.transactions.exists()
    assert other_card.last4 == ""
    assert [each.account.name for each in coverage(alice, date(2026, 10, 20))] == ["Visa"]
    # The next file like it still finds the first card.
    assert intake.inspect(alice, fixture_bytes("cibc_visa.qfx")).match.account.name == "Visa"


def test_what_is_ticked_in_a_file_from_another_account_still_comes_in(
    client_alice, elsewhere, other_card
):
    data = {
        **untouched(client_alice, elsewhere.group),
        f"save_balance_{elsewhere.pk}": "on",
        f"include_{elsewhere.rows.first().pk}": "on",
    }
    client_alice.post(elsewhere.group.get_absolute_url(), data)
    assert other_card.transactions.count() == 1
    assert other_card.balances.get().balance == Decimal("844.67")
    elsewhere.refresh_from_db()
    assert elsewhere.status == BatchStatus.COMMITTED


def test_a_counted_balance_leaves_out_a_file_from_another_account(
    client_alice, actor, alice, silent, bmo_bank_csv
):
    services.confirm_group(actor, silent.group)
    two = banking.create_account(
        actor, user=alice, name="Two", type="chequing", opening_balance=100, balance_date=OCT
    )
    again = services.create_batch(actor, two, bmo_bank_csv)
    form = client_alice.get(again.group.get_absolute_url()).context["form"]
    offer = form.offers[again.pk]
    assert (offer.counted, offer.ticked, offer.amount) == (True, False, Decimal(100))


def test_an_edited_balance_is_saved_as_typed(client_alice, stated):
    data = review(stated, **{f"balance_{stated.pk}": "812.00"})
    client_alice.post(stated.group.get_absolute_url(), data)
    assert BalanceSnapshot.objects.get().balance == Decimal("812.00")


def test_a_counted_balance_leaves_out_unticked_rows(client_alice, actor, silent):
    banking.record_balance(actor, silent.account, date(2026, 9, 1), Decimal("1000.00"))
    data = review(silent)
    skipped = silent.rows.first()
    del data[f"include_{skipped.pk}"]
    total = sum(row.amount for row in silent.rows.all()) - skipped.amount
    page = client_alice.post(silent.group.get_absolute_url(), data)
    assert page.status_code == 302, page.context["form"].errors
    latest = BalanceSnapshot.objects.order_by("-date").first()
    assert latest.balance == Decimal("1000.00") + total


def test_a_ticked_balance_needs_an_amount(client_alice, stated):
    data = review(stated, **{f"balance_{stated.pk}": ""})
    page = client_alice.post(stated.group.get_absolute_url(), data)
    assert page.status_code == 200
    assert page.context["form"].errors
    assert ImportBatch.objects.get().status == BatchStatus.PARSED


def test_a_balance_typed_where_none_was_offered_is_saved(client_alice, silent):
    page = client_alice.get(silent.group.get_absolute_url()).content.decode()
    assert f"save_balance_{silent.pk}" not in page and "None" not in page  # no box to miss
    data = review(silent, **{f"balance_{silent.pk}": "1850.25"})
    page = client_alice.post(silent.group.get_absolute_url(), data, follow=True)
    assert b"Updated 1 balance." in page.content
    snapshot = BalanceSnapshot.objects.get(account=silent.account)
    assert (snapshot.balance, snapshot.date) == (Decimal("1850.25"), silent.last_date)


def test_a_new_amount_left_unticked_is_asked_about(client_alice, actor, card, stated):
    """This day already has a balance, so the offer starts unticked; nothing is dropped quietly."""
    banking.record_balance(actor, card, date(2026, 10, 15), Decimal("800.00"))
    data = review(stated, **{f"balance_{stated.pk}": "812.00"})
    page = client_alice.post(stated.group.get_absolute_url(), data)
    assert "Tick it to save this balance" in page.content.decode()
    data[f"save_balance_{stated.pk}"] = "on"
    client_alice.post(stated.group.get_absolute_url(), data)
    assert BalanceSnapshot.objects.get(account=card).balance == Decimal("812.00")


def test_a_replaced_balance_is_said_with_nothing_else_new(client_alice, actor, card, stated):
    """ISSUE-502: it changed the balance and said "Nothing new to import"."""
    banking.record_balance(actor, card, date(2026, 10, 15), Decimal("800.00"))
    data = review(stated, **{f"save_balance_{stated.pk}": "on"})
    data = {name: value for name, value in data.items() if not name.startswith("include_")}
    page = client_alice.post(stated.group.get_absolute_url(), data, follow=True)
    content = page.content.decode()
    assert not Transaction.objects.exists()
    assert "Updated 1 balance." in content and "Nothing new to import" not in content
    assert "Import done" in content and "<strong>$844.67</strong> owed on Oct 15" in content
    # No row of zeros above it, and no transactions to undo.
    assert "after refunds, in CAD" not in content and "Changed your mind?" not in content


def test_an_import_that_only_replaced_a_balance_offers_to_change_it(
    client_alice, actor, card, stated
):
    """ISSUE-510: undoing it "deleted 0 transactions" and left the balance."""
    banking.record_balance(actor, card, date(2026, 10, 15), Decimal("800.00"))
    data = review(stated, **{f"save_balance_{stated.pk}": "on"})
    data = {name: value for name, value in data.items() if not name.startswith("include_")}
    undo = reverse("import_undo", args=[stated.pk])
    change = f"{reverse('balance_create', args=[card.pk])}?date=2026-10-15"
    group = client_alice.post(stated.group.get_absolute_url(), data, follow=True)
    for page in (group, client_alice.get(stated.get_absolute_url())):
        assert undo not in page.content.decode()
        assert f'href="{change}">Change the balance</a>' in page.content.decode()
    page = client_alice.get(undo).content.decode()
    assert "This import can't be undone" in page and f'href="{change}"' in page
    assert "$844.67" in page and "0 transactions" not in page and "Undo import</button>" not in page
    assert 'value="2026-10-15"' in client_alice.get(change).content.decode()


def test_undo_says_a_replaced_balance_stays(client_alice, actor, card, stated):
    banking.record_balance(actor, card, date(2026, 10, 15), Decimal("800.00"))
    data = review(stated, **{f"save_balance_{stated.pk}": "on"})
    client_alice.post(stated.group.get_absolute_url(), data)
    undo = reverse("import_undo", args=[stated.pk])
    page = client_alice.get(undo).content.decode()
    assert "This deletes the" in page and "$844.67, stays" in page
    done = client_alice.post(undo, follow=True).content.decode()
    assert "removed its transactions. Your balance for Oct 15 stays." in done
    assert not Transaction.objects.exists()
    assert BalanceSnapshot.objects.get(account=card).balance == Decimal("844.67")


def test_undo_says_an_added_balance_goes(client_alice, stated):
    client_alice.post(stated.group.get_absolute_url(), review(stated))
    page = client_alice.get(reverse("import_undo", args=[stated.pk])).content.decode()
    assert "The balance it added for" in page and "$844.67, goes too" in page
    assert "stays:" not in page


def test_a_replaced_balance_is_said_next_to_the_transactions(client_alice, actor, card, stated):
    banking.record_balance(actor, card, date(2026, 10, 15), Decimal("800.00"))
    data = review(stated, **{f"save_balance_{stated.pk}": "on"})
    page = client_alice.post(stated.group.get_absolute_url(), data, follow=True)
    content = page.content.decode()
    assert "Imported " in content and "Updated 1 balance." in content
    assert "<strong>$844.67</strong> owed on Oct 15" in content


@pytest.mark.parametrize("before", ["800.00", "844.67"])
def test_a_balance_that_stays_is_not_called_updated(client_alice, actor, card, stated, before):
    """Left unticked, or already what the file says."""
    banking.record_balance(actor, card, date(2026, 10, 15), Decimal(before))
    data = {name: value for name, value in review(stated).items() if "include_" not in name}
    data.pop(f"save_balance_{stated.pk}", None)
    page = client_alice.post(stated.group.get_absolute_url(), data, follow=True)
    content = page.content.decode()
    assert "Nothing new to import." in content and "Updated" not in content
    assert "owed on Oct 15" not in content


def test_recap_offers_to_add_a_missing_balance(client_alice, silent):
    page = client_alice.post(silent.group.get_absolute_url(), review(silent), follow=True)
    assert reverse("balance_create", kwargs={"pk": silent.account.pk}) in page.content.decode()


# --- The review's groups and the recap ----------------------------------------------------------


def test_review_sorts_rows_by_what_they_need(client_alice, stated):
    page = client_alice.get(stated.group.get_absolute_url())
    (file,) = page.context["files"]
    groups = {key: [row.merchant_name for row, *_ in rows] for key, _, _, rows, _ in file.groups}
    # A built-in match and the card payment need nothing; every row is in exactly one group.
    assert any("Payment" in name for name in groups["ready"])
    assert sum(len(names) for names in groups.values()) == stated.row_count
    assert "Transfer 1" in file.ready_summary


def test_card_payment_is_a_transfer_not_income(actor, stated):
    services.confirm_group(actor, stated.group)
    payment = Transaction.objects.get(amount=Decimal("500.00"))
    assert payment.kind == TransactionKind.TRANSFER


def test_recap_points_at_possible_transfers(client_alice, actor, alice, stated):
    from apps.transactions import services as transactions

    services.confirm_group(actor, stated.group)
    assert recap.for_group(stated.group).possible_transfers == 0
    bought = Transaction.objects.filter(amount__lt=0).first()
    other = banking.create_account(actor, user=alice, name="Cash", type="chequing")
    transactions.create_transaction(
        actor, account=other, date=bought.date, merchant_name="Deposit", amount=-bought.amount
    )
    Transaction.objects.filter(pk=bought.pk).update(category=None, category_source="")
    assert recap.for_group(stated.group).possible_transfers == 1
    page = client_alice.get(stated.group.get_absolute_url()).content.decode()
    assert "1 amount looks moved between your own accounts." in page


def test_recap_adds_up_the_import(actor, alice, stated):
    dining = Category.objects.for_user(alice).get(name="Dining")
    budgets.create_budget(
        actor, user=alice, category=dining, amount=Decimal("40.00"), start_date=OCT
    )
    services.confirm_group(actor, stated.group, closing={stated.pk: Decimal("844.67")})
    found = recap.for_group(stated.group, today=date(2026, 10, 20))
    assert found.count == 3
    assert found.spent == Decimal("1344.67")
    assert found.received == 0
    assert found.transfers == 1
    assert found.categories[0][1:] == (Decimal("1299.00"), 100)
    assert [str(row.budget.category) for row in found.over] == ["Dining"]
    assert [(batch.pk, newer) for batch, newer in found.balances] == [(stated.pk, None)]


def test_recap_doesnt_call_unsorted_money_income(client_alice, actor, chequing):
    rows = [
        "First Bank Card,Transaction Type,Date Posted, Transaction Amount,Description",
        "'500000',CREDIT,20261216,600.00,[DS]WEALTHSIMPLE CASH TRANSFER",
        "'500000',CREDIT,20261217,40.00,[DS]SOMETHING ODD",
    ]
    batch = services.create_batch(actor, chequing, "\r\n".join(rows).encode())
    page = client_alice.post(batch.group.get_absolute_url(), review(batch), follow=True)
    found = page.context["recap"]
    assert (found.transfers, found.received, found.unsorted_in) == (1, Decimal("40"), Decimal("40"))
    html = page.content.decode()
    assert "not sorted yet" in html and "income, not transfers" not in html


def test_recap_is_none_without_transactions(stated):
    assert recap.for_group(stated.group) is None


def test_recap_page_reads_well(client_alice, stated):
    page = client_alice.post(stated.group.get_absolute_url(), review(stated), follow=True)
    content = page.content.decode()
    assert "Import done" in content
    assert "Where it went" in content
    assert "data-ask" not in content  # AI is off
