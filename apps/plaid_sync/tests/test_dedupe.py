"""Plaid vs imported duplicates on overlapping fixtures: a BMO statement
(imports/tests/fixtures/bmo_bank_plaid_overlap.csv) and Plaid's rows for the same weeks, with
Plaid's later posting dates and its own merchant names. Covers sync after import, import after
sync, and merging a manual account into a Plaid account."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from apps.banking import merge
from apps.banking import services as banking
from apps.banking.models import BalanceSnapshot
from apps.core.audit import Actor
from apps.core.timebudget import TimeBudget
from apps.imports import services as imports
from apps.imports.models import BatchStatus
from apps.imports.tests.conftest import fixture_bytes
from apps.plaid_sync import sync
from apps.transactions import services as transactions
from apps.transactions.models import Category, CategorySource, Transaction

from .conftest import make_credentials, make_item, sync_page, synced
from .test_sync import plaid_account


def overlap(day, transaction_id, amount, description, merchant=""):
    """Plaid's version of a statement row, posted on `day` of October 2026."""
    return synced(
        transaction_id,
        date=date(2026, 10, day),
        amount=Decimal(amount),
        description=description,
        merchant_name=merchant,
        category_primary="",
        category_detailed="",
        category_confidence="",
    )


# Plaid's rows for the statement's weeks: six repeat it, a Shell purchase has the same amount
# as a Tim Hortons one on the same day, and one is newer than the statement.
OVERLAP = [
    overlap(2, "p-pizza", "45.67", "PIZZA NOVA #123 TORONTO", "Pizza Nova"),
    overlap(2, "p-etransfer", "1500.00", "INTERAC E-TRANSFER SENT"),
    overlap(5, "p-rogers", "89.99", "ROGERS WIRELESS PAYMENT", "Rogers"),
    overlap(8, "p-loblaws", "12.34", "LOBLAWS #1234", "Loblaws"),
    overlap(8, "p-coffee-1", "4.50", "STARBUCKS STORE 4567", "Starbucks"),
    overlap(8, "p-coffee-2", "4.50", "STARBUCKS STORE 4567", "Starbucks"),
    overlap(9, "p-shell", "20.00", "SHELL C01234", "Shell"),
    overlap(20, "p-new", "7.25", "STARBUCKS STORE 4567", "Starbucks"),
]
REPEATED = 6


@pytest.fixture
def actor(alice):
    return Actor.for_user(alice)


@pytest.fixture
def item(alice):
    return make_item(make_credentials(alice))


@pytest.fixture
def chequing(item):
    return plaid_account(item)


def import_statement(actor, account, excluded=()):
    batch = imports.create_batch(actor, account, fixture_bytes("bmo_bank_plaid_overlap.csv"))
    imports.confirm_group(actor, batch.group, excluded=excluded)
    batch.refresh_from_db()
    return batch


def run_sync(fake_plaid, item, *pages):
    fake_plaid.sync_pages = list(pages)
    return sync.sync_item(Actor.system(), item, TimeBudget(60))


def rows(account):
    return list(Transaction.objects.filter(account=account).order_by("date", "merchant_name"))


# --- sync after import ---


def test_sync_merges_rows_the_statement_already_has(fake_plaid, actor, item, chequing):
    batch = import_statement(actor, chequing)
    result = run_sync(fake_plaid, item, sync_page(added=OVERLAP))

    assert (result.added, result.merged) == (2, REPEATED)
    saved = rows(chequing)
    # 7 statement rows + Shell + the newer coffee; the 6 repeats became one row each.
    assert len(saved) == 9
    by_id = {row.plaid_transaction_id: row for row in saved}
    pizza = by_id["p-pizza"]
    assert (pizza.merchant_name, pizza.date, pizza.source) == (
        "Pizza Nova",
        date(2026, 10, 2),
        "plaid",
    )
    assert pizza.import_batch is None
    assert by_id["p-rogers"].merchant_name == "Rogers"
    assert {"p-coffee-1", "p-coffee-2", "p-shell", "p-new"} <= by_id.keys()
    tims = [row for row in saved if row.merchant_name == "Tim Hortons"]
    assert len(tims) == 1 and tims[0].source == "import" and tims[0].import_batch == batch
    assert "6 matched to imported transactions" in result.summary()


def test_merged_rows_keep_the_users_choices(fake_plaid, alice, actor, item, chequing):
    import_statement(actor, chequing)
    loblaws = Transaction.objects.get(account=chequing, merchant_name="Loblaws")
    transactions.update_transaction(actor, loblaws, notes="weekly shop")
    transactions.recategorize(actor, loblaws, Category.objects.get(user=alice, name="Groceries"))

    run_sync(fake_plaid, item, sync_page(added=OVERLAP))

    loblaws.refresh_from_db()
    assert loblaws.plaid_transaction_id == "p-loblaws"
    assert loblaws.notes == "weekly shop"
    assert loblaws.category_source == CategorySource.USER


def test_undoing_the_import_keeps_merged_rows(fake_plaid, actor, item, chequing):
    batch = import_statement(actor, chequing)
    run_sync(fake_plaid, item, sync_page(added=OVERLAP))

    imports.undo_batch(actor, batch)

    remaining = rows(chequing)
    assert len(remaining) == 8
    assert all(row.source == "plaid" for row in remaining)


def test_later_plaid_changes_reach_the_merged_row(fake_plaid, actor, item, chequing):
    import_statement(actor, chequing)
    run_sync(fake_plaid, item, sync_page(added=OVERLAP))
    fixed = overlap(3, "p-pizza", "46.67", "PIZZA NOVA #123 TORONTO", "Pizza Nova")

    run_sync(fake_plaid, item, sync_page(modified=[fixed], removed=["p-loblaws"]))

    pizza = Transaction.objects.get(account=chequing, plaid_transaction_id="p-pizza")
    assert (pizza.amount, pizza.date, pizza.merchant_name) == (
        Decimal("-46.67"),
        date(2026, 10, 3),
        "Pizza Nova",
    )
    assert not Transaction.objects.filter(account=chequing, merchant_name="Loblaws").exists()


def test_a_pending_row_merges_and_then_posts_in_place(fake_plaid, actor, item, chequing):
    import_statement(actor, chequing)
    pending = replace(overlap(6, "p-pending", "12.34", "LOBLAWS #1234", "Loblaws"), pending=True)
    run_sync(fake_plaid, item, sync_page(added=[pending]))
    posted = replace(
        overlap(8, "p-posted", "12.34", "LOBLAWS #1234", "Loblaws"),
        pending_transaction_id="p-pending",
    )

    result = run_sync(fake_plaid, item, sync_page(added=[posted], removed=["p-pending"]))

    loblaws = Transaction.objects.filter(account=chequing, merchant_name="Loblaws")
    assert loblaws.count() == 1
    assert (loblaws[0].plaid_transaction_id, loblaws[0].pending) == ("p-posted", False)
    assert (result.added, result.updated, result.merged) == (0, 1, 0)


def test_a_tie_keeps_both_rows(fake_plaid, actor, item, chequing):
    import_statement(actor, chequing)
    # The statement's Loblaws is on the 6th; Plaid's two are a day either side of it.
    tied = [
        overlap(5, "p-a", "12.34", "LOBLAWS", "Loblaws"),
        overlap(7, "p-b", "12.34", "LOBLAWS", "Loblaws"),
    ]
    result = run_sync(fake_plaid, item, sync_page(added=tied))

    assert (result.added, result.merged) == (2, 0)
    assert Transaction.objects.filter(account=chequing, merchant_name="Loblaws").count() == 3


def test_an_older_synced_row_blocks_the_merge(fake_plaid, actor, item, chequing):
    # The user imported a statement over rows Plaid already had and kept the duplicate.
    run_sync(fake_plaid, item, sync_page(added=[OVERLAP[3]]))
    import_statement(actor, chequing)
    assert Transaction.objects.filter(account=chequing, merchant_name="Loblaws").count() == 2

    later = overlap(8, "p-loblaws-2", "12.34", "LOBLAWS #1234", "Loblaws")
    result = run_sync(fake_plaid, item, sync_page(added=[later]))

    assert result.merged == 0
    assert Transaction.objects.filter(account=chequing, merchant_name="Loblaws").count() == 3


def test_other_accounts_and_manual_rows_are_never_merged(fake_plaid, alice, actor, item, chequing):
    savings = plaid_account(item, "acc-sav", "Savings", type="savings")
    import_statement(actor, savings)
    transactions.create_transaction(
        actor,
        account=chequing,
        merchant_name="Loblaws",
        amount=Decimal("-12.34"),
        date=date(2026, 10, 6),
    )

    result = run_sync(fake_plaid, item, sync_page(added=OVERLAP))

    assert result.merged == 0
    assert Transaction.objects.filter(account=savings).count() == 7


# --- import after sync ---


def test_the_review_flags_rows_plaid_already_synced(
    client, fake_plaid, alice, actor, item, chequing
):
    run_sync(fake_plaid, item, sync_page(added=OVERLAP))
    batch = imports.create_batch(actor, chequing, fixture_bytes("bmo_bank_plaid_overlap.csv"))

    flagged = {row.merchant_name: row.duplicate_of for row in batch.rows.all() if row.duplicate_of}
    assert len([row for row in batch.rows.all() if row.duplicate_of_id]) == REPEATED
    assert flagged["Pizza Nova"].plaid_transaction_id == "p-pizza"
    assert flagged["Rogers"].plaid_transaction_id == "p-rogers"
    assert not batch.rows.get(merchant_name="Tim Hortons").duplicate_of_id

    client.force_login(alice)
    page = client.get(reverse("import_group", args=[batch.group.pk])).content.decode()
    assert page.count("Already synced from Plaid") == REPEATED


def test_confirming_the_review_skips_the_flagged_rows(fake_plaid, actor, item, chequing):
    run_sync(fake_plaid, item, sync_page(added=OVERLAP))
    batch = imports.create_batch(actor, chequing, fixture_bytes("bmo_bank_plaid_overlap.csv"))
    flagged = [row.pk for row in batch.rows.all() if row.is_duplicate]

    imports.confirm_group(actor, batch.group, excluded=flagged)

    assert len(rows(chequing)) == len(OVERLAP) + 1  # only Tim Hortons is new


# --- merging a manual account into a Plaid account ---


@pytest.fixture
def manual(actor):
    return banking.create_account(actor, name="BMO Chequing", type="chequing")


def test_merge_moves_history_and_merges_repeats(fake_plaid, actor, item, chequing, manual):
    run_sync(fake_plaid, item, sync_page(added=OVERLAP))
    batch = import_statement(actor, manual)
    banking.record_balance(actor, manual, date(2026, 9, 30), Decimal("2000"))
    banking.record_balance(actor, manual, date(2026, 10, 20), Decimal("100"))
    banking.record_balance(actor, chequing, date(2026, 10, 20), Decimal("300"), source="plaid")
    transactions.create_transaction(
        actor,
        account=manual,
        merchant_name="Cash gift",
        amount=Decimal("50"),
        date=date(2026, 9, 1),
    )

    result = merge.merge_into_plaid(actor, manual, chequing)

    assert (result.moved, result.merged, result.balances) == (8, REPEATED, 1)
    saved = rows(chequing)
    assert len(saved) == len(OVERLAP) + 2  # Tim Hortons and the cash gift join
    batch.refresh_from_db()
    assert batch.account == chequing
    balances = dict(BalanceSnapshot.objects.filter(account=chequing).values_list("date", "balance"))
    assert balances == {date(2026, 9, 30): Decimal("2000"), date(2026, 10, 20): Decimal("300")}
    manual.refresh_from_db()
    assert manual.archived and not manual.transactions.exists()
    # Undoing the statement now removes only what Plaid never had.
    imports.undo_batch(actor, batch)
    assert len(rows(chequing)) == len(OVERLAP) + 1


def test_merge_is_refused_while_the_account_has_imported_activity(actor, item, manual):
    from apps.banking.models import InvestmentTransaction

    investments = banking.create_account(actor, name="TFSA", type="tfsa")
    target = banking.create_account(actor, name="Plaid TFSA", type="tfsa")
    target.source, target.plaid_item, target.plaid_account_id = "plaid", item, "acc-t"
    target.save()
    InvestmentTransaction.objects.create(
        user=investments.user,
        account=investments,
        plaid_investment_transaction_id="import:x",
        date=date(2026, 10, 1),
        type="cash",
        amount=Decimal("500"),
    )
    with pytest.raises(ValidationError, match="Undo those activity files first"):
        merge.merge_into_plaid(actor, investments, target)
    investments.refresh_from_db()
    assert not investments.archived


def test_merge_keeps_the_synced_row_when_only_it_has_the_users_input(
    fake_plaid, alice, actor, item, chequing, manual
):
    run_sync(fake_plaid, item, sync_page(added=OVERLAP))
    import_statement(actor, manual)
    synced_row = Transaction.objects.get(plaid_transaction_id="p-loblaws")
    transactions.update_transaction(actor, synced_row, notes="from Plaid")

    merge.merge_into_plaid(actor, manual, chequing)

    loblaws = Transaction.objects.get(account=chequing, merchant_name="Loblaws")
    assert loblaws.pk == synced_row.pk and loblaws.notes == "from Plaid"


def test_merge_unlinks_a_transfer_between_the_two_accounts(
    fake_plaid, actor, item, chequing, manual
):
    run_sync(fake_plaid, item, sync_page(added=[overlap(20, "p-in", "-100.00", "TRANSFER IN")]))
    out = transactions.create_transaction(
        actor,
        account=manual,
        merchant_name="Transfer",
        amount=Decimal("-100"),
        date=date(2026, 10, 20),
    )
    transactions.mark_transfer(actor, out, Transaction.objects.get(plaid_transaction_id="p-in"))

    merge.merge_into_plaid(actor, manual, chequing)

    out.refresh_from_db()
    assert out.account == chequing and out.transfer_pair is None


def test_merge_is_refused_for_other_currencies_plaid_sources_and_pending_files(
    actor, item, chequing, manual
):
    usd = banking.create_account(actor, name="USD", type="chequing", currency="USD")
    with pytest.raises(ValidationError):
        merge.merge_into_plaid(actor, usd, chequing)
    with pytest.raises(ValidationError):
        merge.merge_into_plaid(actor, chequing, chequing)
    imports.create_batch(actor, manual, fixture_bytes("bmo_bank_plaid_overlap.csv"))
    with pytest.raises(ValidationError, match="waiting for review"):
        merge.merge_into_plaid(actor, manual, chequing)
    assert not manual.transactions.exists()
    assert manual.import_batches.get().status == BatchStatus.PARSED


def test_merge_page(client, fake_plaid, alice, bob, actor, item, chequing, manual):
    run_sync(fake_plaid, item, sync_page(added=OVERLAP))
    import_statement(actor, manual)
    client.force_login(alice)

    detail = client.get(manual.get_absolute_url()).content.decode()
    assert reverse("account_merge", args=[manual.pk]) in detail
    assert (
        reverse("account_merge", args=[chequing.pk])
        not in client.get(chequing.get_absolute_url()).content.decode()
    )
    bobs = plaid_account(make_item(make_credentials(bob), n=2), name="Bob's")
    page = client.get(reverse("account_merge", args=[manual.pk])).content.decode()
    assert "Bob&#x27;s" not in page and "Chequing" in page

    refused = client.post(reverse("account_merge", args=[manual.pk]), {"target": bobs.pk})
    assert refused.status_code == 200 and manual.transactions.exists()

    response = client.post(reverse("account_merge", args=[manual.pk]), {"target": chequing.pk})
    assert response.status_code == 302 and response.url == chequing.get_absolute_url()
    manual.refresh_from_db()
    assert manual.archived
    assert len(rows(chequing)) == len(OVERLAP) + 1


def test_merge_page_without_plaid_accounts(client, alice, manual):
    client.force_login(alice)
    page = client.get(reverse("account_merge", args=[manual.pk])).content.decode()
    assert "no Plaid account in CAD" in page
    assert (
        reverse("account_merge", args=[manual.pk])
        not in client.get(manual.get_absolute_url()).content.decode()
    )
