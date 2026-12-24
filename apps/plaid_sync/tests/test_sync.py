from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.banking.models import Account
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.core.timebudget import TimeBudget
from apps.plaid_sync import client, sync
from apps.plaid_sync.models import ItemStatus, PlaidItem, Status
from apps.transactions import services as transaction_services
from apps.transactions.models import (
    Category,
    CategorySource,
    MerchantRule,
    Transaction,
    TransactionKind,
)

from .conftest import make_credentials, make_item, sync_page, synced


@pytest.fixture
def item(alice):
    return make_item(make_credentials(alice))


def plaid_account(item, plaid_account_id="acc-chq", name="Chequing", **fields):
    fields.setdefault("type", "chequing")
    fields.setdefault("currency", "CAD")
    return Account.objects.create(
        user=item.user,
        name=name,
        source="plaid",
        plaid_item=item,
        plaid_account_id=plaid_account_id,
        **fields,
    )


@pytest.fixture
def chequing(item):
    return plaid_account(item)


@pytest.fixture
def savings(item):
    return plaid_account(item, "acc-sav", "Savings", type="savings")


def run(item, budget=None, actor=None):
    return sync.sync_item(actor or Actor.system(), item, budget or TimeBudget(60))


def category(user, name):
    return Category.objects.get(user=user, name=name)


def test_first_sync_saves_cleaned_rows_and_the_cursor(fake_plaid, item, chequing):
    fake_plaid.sync_pages = [
        sync_page(
            added=[
                synced(
                    description="STARBUCKS 123456789 TORONTO ON",
                    amount=Decimal("4.5"),
                )
            ],
            next_cursor="cursor-1",
        )
    ]
    result = run(item)
    assert (result.added, result.caught_up, result.error) == (1, True, "")
    row = Transaction.objects.get()
    assert row.amount == Decimal("-4.50")  # Plaid counts money out as positive
    assert (row.account, row.currency, row.source) == (chequing, "CAD", "plaid")
    assert (row.plaid_transaction_id, row.pending) == ("txn-1", False)
    assert row.merchant_name == "Starbucks"
    assert "123456789" not in row.raw_description
    assert row.description_hash
    assert row.category == category(item.user, "Dining")
    assert (row.category_source, row.confidence) == (CategorySource.PLAID, Decimal("0.95"))
    assert row.kind == TransactionKind.EXPENSE
    item.refresh_from_db()
    assert item.transactions_cursor == item.pagination_cursor == "cursor-1"
    assert item.sync_pending is False
    assert item.last_synced_at is not None
    assert fake_plaid.sync_calls == [(item.credentials.client_id, item.access_token, "")]
    assert AuditEvent.objects.filter(
        actor_type="system", action="create", object_type="transactions.transaction"
    ).exists()


def test_applying_a_page_twice_changes_nothing(fake_plaid, item, chequing):
    page = sync_page(added=[synced()])
    fake_plaid.sync_pages = [page, page]
    run(item)
    result = run(item)
    assert Transaction.objects.count() == 1
    assert (result.added, result.updated) == (0, 1)


def test_pages_resume_from_the_last_saved_cursor(fake_plaid, item, chequing):
    fake_plaid.sync_pages = [
        sync_page(added=[synced("txn-1")], next_cursor="cursor-1", has_more=True),
        client.Unreachable(),
    ]
    result = run(item)
    assert result.added == 1
    assert result.error == sync.UNREACHABLE
    assert result.caught_up is False
    item.refresh_from_db()
    # The first page stays saved; the run's starting point is kept for a restart.
    assert (item.transactions_cursor, item.pagination_cursor) == ("cursor-1", "")
    assert item.sync_pending is True

    fake_plaid.sync_pages = [sync_page(added=[synced("txn-2")], next_cursor="cursor-2")]
    result = run(item)
    assert fake_plaid.sync_calls[-1][2] == "cursor-1"
    assert result.caught_up is True
    assert Transaction.objects.count() == 2
    item.refresh_from_db()
    assert item.transactions_cursor == item.pagination_cursor == "cursor-2"


class StepClock:
    """Each read moves time on by `step` seconds."""

    def __init__(self, step):
        self.now, self.step = 0, step

    def __call__(self):
        self.now += self.step
        return self.now


def test_stops_between_pages_when_time_runs_out(fake_plaid, item, chequing):
    fake_plaid.sync_pages = [
        sync_page(added=[synced("txn-1")], next_cursor="cursor-1", has_more=True),
        sync_page(added=[synced("txn-2")], next_cursor="cursor-2"),
    ]
    # A 15s budget started at 10s: checked at 20s (time left), then at 30s (out of time).
    result = run(item, TimeBudget(15, clock=StepClock(10)))
    assert (result.added, result.caught_up) == (1, False)
    assert sync.OUT_OF_TIME in result.summary()
    assert len(fake_plaid.sync_calls) == 1


def test_no_time_left_calls_nothing(fake_plaid, item, chequing):
    result = run(item, TimeBudget(0))
    assert fake_plaid.sync_calls == []
    assert result.caught_up is False


def test_a_pending_row_posts_in_place_keeping_the_users_choices(fake_plaid, alice, item, chequing):
    fake_plaid.sync_pages = [
        sync_page(added=[synced("txn-pending", pending=True, amount=Decimal("4.00"))])
    ]
    run(item)
    row = Transaction.objects.get()
    assert row.pending is True
    actor = Actor.for_user(alice)
    transaction_services.update_transaction(actor, row, merchant_name="Morning coffee")
    transaction_services.recategorize(actor, row, category(alice, "Entertainment"))

    fake_plaid.sync_pages = [
        sync_page(
            added=[
                synced(
                    "txn-posted",
                    pending_transaction_id="txn-pending",
                    amount=Decimal("4.75"),
                    date=date(2026, 10, 21),
                )
            ],
            removed=["txn-pending"],
            next_cursor="cursor-2",
        )
    ]
    result = run(item)
    assert (result.added, result.updated, result.removed) == (0, 1, 0)
    posted = Transaction.objects.get()
    assert posted.pk == row.pk
    assert (posted.plaid_transaction_id, posted.pending) == ("txn-posted", False)
    assert (posted.amount, posted.date) == (Decimal("-4.75"), date(2026, 10, 21))
    assert posted.merchant_name == "Morning coffee"
    assert posted.category == category(alice, "Entertainment")
    assert posted.category_source == CategorySource.USER


def test_modified_rows_take_plaids_amount_and_keep_the_merchant(fake_plaid, alice, item, chequing):
    fake_plaid.sync_pages = [sync_page(added=[synced()])]
    run(item)
    row = Transaction.objects.get()
    transaction_services.update_transaction(Actor.for_user(alice), row, merchant_name="Coffee")
    fake_plaid.sync_pages = [sync_page(modified=[synced(amount=Decimal("5.25"))])]
    result = run(item)
    assert result.updated == 1
    row.refresh_from_db()
    assert (row.amount, row.merchant_name) == (Decimal("-5.25"), "Coffee")


def test_removed_rows_are_deleted_and_their_transfer_half_unlinked(
    fake_plaid, item, chequing, savings
):
    fake_plaid.sync_pages = [
        sync_page(
            added=[
                synced("out", amount=Decimal("500"), **transfer_category("TRANSFER_OUT")),
                synced(
                    "in",
                    account_id="acc-sav",
                    amount=Decimal("-500"),
                    **transfer_category("TRANSFER_IN"),
                ),
            ]
        )
    ]
    run(item)
    kept = Transaction.objects.get(plaid_transaction_id="in")
    assert kept.transfer_pair_id
    fake_plaid.sync_pages = [sync_page(removed=["out", "unknown"])]
    result = run(item)
    assert result.removed == 1
    kept.refresh_from_db()
    assert kept.transfer_pair_id is None
    assert Transaction.objects.count() == 1


def test_rows_for_unknown_accounts_or_other_currencies_are_skipped(fake_plaid, item, chequing):
    fake_plaid.sync_pages = [
        sync_page(
            added=[
                synced("a", account_id="acc-not-loaded"),
                synced("b", currency="USD"),
                synced("c", currency=""),
                synced("d"),
            ]
        )
    ]
    result = run(item)
    assert (result.added, result.skipped) == (1, 3)
    assert "Skipped 3" in result.summary()


def test_e_transfers_never_keep_the_counterpartys_name(fake_plaid, item, chequing):
    fake_plaid.sync_pages = [
        sync_page(
            added=[
                synced(
                    description="INTERAC E-TRANSFER JANE EXAMPLE",
                    merchant_name="Jane Example",
                    amount=Decimal("900"),
                    **transfer_category("TRANSFER_OUT"),
                )
            ]
        )
    ]
    run(item)
    row = Transaction.objects.get()
    assert row.merchant_name == "E-transfer (sent)"
    # Rent paid by e-transfer is spending: Plaid's "transfer" alone doesn't make it one.
    assert row.category is None
    assert row.kind == TransactionKind.EXPENSE


def test_synced_e_transfers_take_the_persons_label(fake_plaid, item, chequing):
    old = transaction_services.create_synced_transaction(
        Actor.system(),
        account=chequing,
        plaid_transaction_id="p-old",
        date=date(2026, 9, 1),
        amount=Decimal("-900"),
        pending=False,
        merchant_name="E-transfer (sent)",
        raw_description="Sent to Jane Example",
        category=None,
        category_source="",
    )
    transaction_services.set_label(Actor.for_user(item.user), old, "Rent")
    rule_category = category(item.user, "Rent")
    transaction_services.learn_rule(Actor.for_user(item.user), item.user, "Rent", rule_category)
    fake_plaid.sync_pages = [
        sync_page(
            added=[
                synced(
                    description="INTERAC E-TRANSFER JANE EXAMPLE",
                    merchant_name="Jane Example",
                    amount=Decimal("900"),
                    **transfer_category("TRANSFER_OUT"),
                ),
                synced(
                    transaction_id="t-john",
                    description="INTERAC E-TRANSFER JOHN SAMPLE",
                    amount=Decimal("40"),
                ),
            ]
        )
    ]
    run(item)
    new = Transaction.objects.exclude(pk=old.pk)
    jane = new.get(merchant_name="Rent")
    assert (jane.category, jane.counterparty_hash) == (rule_category, old.counterparty_hash)
    assert new.get(plaid_transaction_id="t-john").merchant_name == "E-transfer (sent)"


def test_plaids_merchant_name_loses_identifiers(fake_plaid, item, chequing):
    fake_plaid.sync_pages = [sync_page(added=[synced(merchant_name="Shop 1234567890")])]
    run(item)
    assert Transaction.objects.get().merchant_name == "Shop"


def test_without_a_merchant_name_the_description_is_cleaned(fake_plaid, item, chequing):
    fake_plaid.sync_pages = [
        sync_page(added=[synced(merchant_name="", description="SQ *PIZZA NOVA #12 TORONTO ON")])
    ]
    run(item)
    assert Transaction.objects.get().merchant_name == "Pizza Nova"


def transfer_category(primary):
    return {"category_primary": primary, "category_detailed": f"{primary}_ACCOUNT_TRANSFER"}


def test_an_exact_learned_rule_beats_plaids_category(fake_plaid, alice, item, chequing):
    MerchantRule.objects.create(
        user=alice, merchant_key="starbucks", category=category(alice, "Entertainment")
    )
    fake_plaid.sync_pages = [sync_page(added=[synced()])]
    run(item)
    row = Transaction.objects.get()
    assert row.category == category(alice, "Entertainment")
    assert (row.category_source, row.confidence) == (CategorySource.LEARNED, Decimal("1.00"))


def test_plaids_category_beats_a_partial_rule_and_keywords(fake_plaid, alice, item, chequing):
    MerchantRule.objects.create(user=alice, merchant_key="tim", category=category(alice, "Travel"))
    fake_plaid.sync_pages = [
        sync_page(
            added=[
                synced(
                    merchant_name="Tim Hortons",
                    category_primary="GENERAL_MERCHANDISE",
                    category_detailed="GENERAL_MERCHANDISE_OTHER",
                    category_confidence="MEDIUM",
                )
            ]
        )
    ]
    run(item)
    row = Transaction.objects.get()
    assert row.category == category(alice, "Shopping")
    assert (row.category_source, row.confidence) == (CategorySource.PLAID, Decimal("0.70"))


@pytest.mark.parametrize(
    ("fields", "expected", "source"),
    [
        # Plaid has no category: the keyword rules still work.
        ({"category_primary": "", "category_detailed": ""}, "Dining", CategorySource.RULE),
        # A detailed category wins over its primary.
        (
            {"category_primary": "FOOD_AND_DRINK", "category_detailed": "FOOD_AND_DRINK_GROCERIES"},
            "Groceries",
            CategorySource.PLAID,
        ),
        # Income needs money in, so a payment out falls through to the rules.
        (
            {"category_primary": "INCOME", "category_detailed": "INCOME_WAGES"},
            "Dining",
            CategorySource.RULE,
        ),
        # An unmapped category falls through too.
        (
            {"category_primary": "GENERAL_SERVICES", "category_detailed": "GENERAL_SERVICES_X"},
            "Dining",
            CategorySource.RULE,
        ),
    ],
)
def test_category_fallbacks(fake_plaid, alice, item, chequing, fields, expected, source):
    fake_plaid.sync_pages = [sync_page(added=[synced(**fields)])]
    run(item)
    row = Transaction.objects.get()
    assert (row.category, row.category_source) == (category(alice, expected), source)


def test_a_renamed_default_category_gets_nothing_from_plaid(fake_plaid, alice, item, chequing):
    Category.objects.filter(user=alice, name="Dining").update(name="Eating out")
    fake_plaid.sync_pages = [sync_page(added=[synced(merchant_name="Corner Bistro")])]
    run(item)
    assert Transaction.objects.get().category is None


def test_low_confidence_from_plaid(fake_plaid, item, chequing):
    fake_plaid.sync_pages = [sync_page(added=[synced(category_confidence="LOW")])]
    run(item)
    assert Transaction.objects.get().confidence == Decimal("0.50")


def test_a_mutation_mid_run_restarts_from_the_runs_first_cursor(fake_plaid, item, chequing):
    item.transactions_cursor = item.pagination_cursor = "cursor-0"
    item.save()
    fake_plaid.sync_pages = [
        sync_page(added=[synced("txn-1")], next_cursor="cursor-1", has_more=True),
        client.PlaidError("TRANSACTIONS_ERROR", sync.MUTATION_DURING_PAGINATION),
        sync_page(added=[synced("txn-1")], next_cursor="cursor-1b", has_more=True),
        sync_page(added=[synced("txn-2")], next_cursor="cursor-2"),
    ]
    result = run(item)
    cursors = [call[2] for call in fake_plaid.sync_calls]
    assert cursors == ["cursor-0", "cursor-1", "cursor-0", "cursor-1b"]
    assert result.caught_up is True
    assert Transaction.objects.count() == 2


def test_a_second_mutation_in_one_sync_stops_it(fake_plaid, item, chequing):
    mutation = client.PlaidError("TRANSACTIONS_ERROR", sync.MUTATION_DURING_PAGINATION)
    fake_plaid.sync_pages = [mutation, mutation]
    result = run(item)
    assert result.error == sync.FAILED.format(code=sync.MUTATION_DURING_PAGINATION)


def test_login_required_marks_the_item_and_a_later_sync_clears_it(fake_plaid, item, chequing):
    fake_plaid.sync_pages = [client.PlaidError("ITEM_ERROR", "ITEM_LOGIN_REQUIRED")]
    result = run(item)
    assert "log in" in result.error
    item.refresh_from_db()
    assert item.status == ItemStatus.LOGIN_REQUIRED
    run(item)
    item.refresh_from_db()
    assert item.status == ItemStatus.OK


@pytest.mark.parametrize("status", [ItemStatus.PENDING_EXPIRATION, ItemStatus.REVOKED])
def test_a_working_sync_keeps_a_status_a_webhook_set(fake_plaid, item, chequing, status):
    PlaidItem.objects.filter(pk=item.pk).update(status=status)
    item.refresh_from_db()
    fake_plaid.sync_pages = [sync_page(added=[synced()])]
    run(item)
    item.refresh_from_db()
    assert item.status == status


def test_other_item_errors_mark_the_item(fake_plaid, item, chequing):
    fake_plaid.sync_pages = [client.PlaidError("ITEM_ERROR", "ITEM_NOT_FOUND")]
    result = run(item)
    assert result.error == sync.FAILED.format(code="ITEM_NOT_FOUND")
    item.refresh_from_db()
    assert item.status == ItemStatus.ERROR


def test_a_request_error_leaves_the_item_ok(fake_plaid, item, chequing):
    fake_plaid.sync_pages = [client.PlaidError("INVALID_INPUT", "INVALID_ACCESS_TOKEN")]
    run(item)
    item.refresh_from_db()
    assert item.status == ItemStatus.OK


@pytest.mark.parametrize(
    ("status", "pending"),
    [("NOT_READY", True), ("INITIAL_UPDATE_COMPLETE", True), ("HISTORICAL_UPDATE_COMPLETE", False)],
)
def test_sync_pending_until_plaid_sends_the_history(fake_plaid, item, chequing, status, pending):
    fake_plaid.sync_pages = [sync_page(update_status=status)]
    run(item)
    item.refresh_from_db()
    assert item.sync_pending is pending


def test_a_page_that_cant_be_saved_is_rolled_back_whole(fake_plaid, monkeypatch, item, chequing):
    real = transaction_services.create_synced_transaction
    calls = []

    def flaky(actor, **fields):
        calls.append(fields)
        if len(calls) == 2:
            raise ValidationError("bad row")
        return real(actor, **fields)

    monkeypatch.setattr(transaction_services, "create_synced_transaction", flaky)
    fake_plaid.sync_pages = [sync_page(added=[synced("a"), synced("b")], next_cursor="cursor-1")]
    result = run(item)
    assert result.error == sync.UNSAVABLE
    assert (result.added, Transaction.objects.count()) == (0, 0)
    item.refresh_from_db()
    assert item.transactions_cursor == ""


def test_another_users_item_is_refused_before_plaid(fake_plaid, bob, item, chequing):
    with pytest.raises(PermissionDenied):
        run(item, actor=Actor.for_user(bob))
    assert fake_plaid.sync_calls == []


# --- Transfers ---


def test_both_halves_of_a_transfer_are_linked(fake_plaid, item, chequing, savings):
    fake_plaid.sync_pages = [
        sync_page(
            added=[
                synced("out", amount=Decimal("500"), **transfer_category("TRANSFER_OUT")),
                synced(
                    "in",
                    account_id="acc-sav",
                    amount=Decimal("-500"),
                    date=date(2026, 10, 22),
                    **transfer_category("TRANSFER_IN"),
                ),
            ]
        )
    ]
    result = run(item)
    assert result.transfers == 1
    out = Transaction.objects.get(plaid_transaction_id="out")
    into = Transaction.objects.get(plaid_transaction_id="in")
    assert (out.transfer_pair, into.transfer_pair) == (into, out)
    for half in (out, into):
        assert half.kind == TransactionKind.TRANSFER
        assert half.category_source == CategorySource.RULE
    assert "1 transfer linked" in result.summary()


def test_two_halves_the_user_said_no_to_stay_apart(fake_plaid, item, chequing, savings):
    def halves(day):
        return [
            synced("out", date=day, amount=Decimal("500"), **transfer_category("TRANSFER_OUT")),
            synced(
                "in",
                account_id="acc-sav",
                date=day,
                amount=Decimal("-500"),
                **transfer_category("TRANSFER_IN"),
            ),
        ]

    fake_plaid.sync_pages = [sync_page(added=halves(date(2026, 10, 20)))]
    run(item)
    out = Transaction.objects.get(plaid_transaction_id="out")
    transaction_services.unmark_transfer(Actor.for_user(item.user), out)
    more = synced("out-2", date=date(2026, 10, 21), amount=Decimal("3"))
    fake_plaid.sync_pages = [sync_page(added=[more], modified=halves(date(2026, 10, 21)))]
    run(item)
    assert not Transaction.objects.filter(transfer_pair__isnull=False).exists()


def test_a_transfer_the_user_marked_once_is_linked_the_next_time(
    fake_plaid, item, chequing, savings
):
    def halves(name, amount):
        return [
            synced(
                f"out-{name}",
                amount=Decimal(amount),
                description="INTERAC E-TRANSFER SENT ALEX EXAMPLE",
                merchant_name="",
            ),
            synced(
                f"in-{name}",
                account_id="acc-sav",
                amount=-Decimal(amount),
                description="INTERAC E-TRANSFER RECEIVED ALEX EXAMPLE",
                merchant_name="",
            ),
        ]

    fake_plaid.sync_pages = [sync_page(added=halves("a", "500"))]
    assert run(item).transfers == 0  # opposite amounts alone are never linked unasked
    first = Transaction.objects.get(plaid_transaction_id="out-a")
    second = Transaction.objects.get(plaid_transaction_id="in-a")
    transaction_services.mark_transfer(Actor.for_user(item.user), first, second)
    fake_plaid.sync_pages = [sync_page(added=halves("b", "80"))]
    assert run(item).transfers == 1
    linked = Transaction.objects.get(plaid_transaction_id="out-b")
    assert linked.transfer_pair.plaid_transaction_id == "in-b"


def test_one_half_looking_like_a_transfer_is_enough(fake_plaid, alice, item, chequing, savings):
    # An imported row in the other account, unpaired and uncategorized.
    Transaction.objects.create(
        user=alice,
        account=savings,
        date=date(2026, 10, 20),
        amount=Decimal("250"),
        currency="CAD",
        merchant_name="Deposit",
        kind=TransactionKind.INCOME,
        source="import",
    )
    fake_plaid.sync_pages = [
        sync_page(
            added=[
                synced(
                    merchant_name="",
                    description="ONLINE TRANSFER",
                    amount=Decimal("250"),
                    **transfer_category("TRANSFER_OUT"),
                )
            ]
        )
    ]
    assert run(item).transfers == 1


def test_opposite_amounts_that_dont_look_like_transfers_stay_apart(
    fake_plaid, item, chequing, savings
):
    fake_plaid.sync_pages = [
        sync_page(
            added=[
                synced("buy", amount=Decimal("20")),
                synced("refund", account_id="acc-sav", amount=Decimal("-20")),
            ]
        )
    ]
    assert run(item).transfers == 0
    assert not Transaction.objects.filter(transfer_pair__isnull=False).exists()


def test_a_tie_links_nothing(fake_plaid, item, chequing, savings):
    fake_plaid.sync_pages = [
        sync_page(
            added=[
                synced("out", amount=Decimal("100"), **transfer_category("TRANSFER_OUT")),
                synced(
                    "in-1",
                    account_id="acc-sav",
                    amount=Decimal("-100"),
                    date=date(2026, 10, 21),
                    merchant_name="Deposit",
                    category_primary="",
                    category_detailed="",
                ),
                synced(
                    "in-2",
                    account_id="acc-sav",
                    amount=Decimal("-100"),
                    date=date(2026, 10, 19),
                    merchant_name="Deposit",
                    category_primary="",
                    category_detailed="",
                ),
            ]
        )
    ]
    assert run(item).transfers == 0


def test_a_row_the_user_settled_is_never_linked(fake_plaid, alice, item, chequing, savings):
    Transaction.objects.create(
        user=alice,
        account=savings,
        date=date(2026, 10, 20),
        amount=Decimal("250"),
        currency="CAD",
        merchant_name="Payroll",
        category=category(alice, "Pay"),
        category_source=CategorySource.USER,
        kind=TransactionKind.INCOME,
        source="import",
    )
    fake_plaid.sync_pages = [
        sync_page(added=[synced(amount=Decimal("250"), **transfer_category("TRANSFER_OUT"))])
    ]
    assert run(item).transfers == 0


# --- Stale syncs ---


def test_is_stale():
    now = timezone.now()
    item = PlaidItem(status=ItemStatus.OK, sync_pending=False, last_synced_at=None)
    assert sync.is_stale(item, now)
    item.last_synced_at = now - timedelta(hours=23)
    assert not sync.is_stale(item, now)
    item.last_synced_at = now - timedelta(hours=24)
    assert sync.is_stale(item, now)
    item.sync_pending, item.last_synced_at = True, now - timedelta(minutes=9)
    assert not sync.is_stale(item, now)
    item.last_synced_at = now - timedelta(minutes=10)
    assert sync.is_stale(item, now)
    item.status = ItemStatus.LOGIN_REQUIRED
    assert not sync.is_stale(item, now)


def test_is_stale_after_a_webhook_or_a_shorter_wait():
    now = timezone.now()
    item = PlaidItem(status=ItemStatus.OK, sync_pending=False, last_synced_at=now)
    assert not sync.is_stale(item, now)
    item.sync_requested_at = now
    assert sync.is_stale(item, now)
    item.status = ItemStatus.LOGIN_REQUIRED
    assert not sync.is_stale(item, now)
    item.status, item.sync_requested_at = ItemStatus.OK, None
    item.last_synced_at = now - timedelta(hours=12)
    assert not sync.is_stale(item, now)
    assert sync.is_stale(item, now, after=timedelta(hours=12))


def test_a_caught_up_sync_clears_the_webhooks_request(fake_plaid, item, chequing):
    PlaidItem.objects.filter(pk=item.pk).update(sync_requested_at=timezone.now())
    item.refresh_from_db()
    assert run(item).caught_up
    item.refresh_from_db()
    assert item.sync_requested_at is None


def test_a_request_made_during_the_sync_stays(fake_plaid, item, chequing):
    later = timezone.now() + timedelta(seconds=30)
    PlaidItem.objects.filter(pk=item.pk).update(sync_requested_at=later)
    item.refresh_from_db()
    run(item)
    item.refresh_from_db()
    assert item.sync_requested_at == later


def test_a_failed_sync_keeps_the_request(fake_plaid, item, chequing):
    PlaidItem.objects.filter(pk=item.pk).update(sync_requested_at=timezone.now())
    item.refresh_from_db()
    fake_plaid.sync_pages = [client.Unreachable()]
    run(item)
    item.refresh_from_db()
    assert item.sync_requested_at is not None


def test_sync_stale_skips_fresh_items_and_keys_that_dont_work(fake_plaid, alice, bob):
    credentials = make_credentials(alice)
    never = make_item(credentials, 1)
    fresh = make_item(credentials, 2)
    fresh.last_synced_at, fresh.sync_pending = timezone.now(), False
    fresh.save()
    login = make_item(credentials, 3)
    login.status = ItemStatus.LOGIN_REQUIRED
    login.save()
    make_item(make_credentials(alice, environment="production", status=Status.SANDBOX_ONLY), 4)
    make_item(make_credentials(bob), 5)
    results = sync.sync_stale(Actor.for_user(alice), alice, TimeBudget(60))
    assert [result.item for result in results] == [never]
    assert [call[1] for call in fake_plaid.sync_calls] == [never.access_token]


def test_sync_stale_refuses_another_user(fake_plaid, alice, bob):
    with pytest.raises(PermissionDenied):
        sync.sync_stale(Actor.for_user(bob), alice, TimeBudget(60))


def test_new_rows_take_an_accepted_merchant_name(fake_plaid, item, chequing):
    """An AI name the user accepted (a MerchantAlias) renames that merchant's new rows, and the
    rule taught on the tidy name categorizes them."""
    actor = Actor.for_user(item.user)
    transaction_services.set_alias(actor, item.user, "Amzn Mktp Ca", "Amazon")
    shopping = category(item.user, "Shopping")
    transaction_services.learn_rule(actor, item.user, "Amazon", shopping)
    fake_plaid.sync_pages = [
        sync_page(added=[synced(description="AMZN MKTP CA", merchant_name="", amount=Decimal("9"))])
    ]
    run(item)
    row = Transaction.objects.get(user=item.user)
    assert (row.merchant_name, row.category) == ("Amazon", shopping)
