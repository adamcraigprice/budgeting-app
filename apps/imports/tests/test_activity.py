from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.banking import services as banking_services
from apps.banking.models import HoldingSnapshot, HoldingSource, InvestmentTransaction
from apps.core.audit import Actor
from apps.imports import activity, services
from apps.imports.models import BatchKind, BatchStatus, ImportBatch, PendingInvestmentRow

DAY = date(2026, 10, 2)


@pytest.fixture
def tfsa(alice):
    return banking_services.create_account(Actor.for_user(alice), name="TFSA", type="tfsa")


def buy(**fields):
    return activity.ActivityRow(
        **{
            "date": DAY,
            "settlement_date": DAY + timedelta(days=1),
            "type": "buy",
            "symbol": "XEQT",
            "name": "iShares Core Equity ETF",
            "quantity": Decimal("10"),
            "price": Decimal("30.5"),
            "amount": Decimal("-305.00"),
            "currency": "CAD",
            **fields,
        }
    )


def deposit(**fields):
    return activity.ActivityRow(
        **{
            "date": DAY,
            "type": "cash",
            "subtype": "contribution",
            "amount": Decimal("500.00"),
            "currency": "CAD",
            **fields,
        }
    )


def stage(account, *rows, **kwargs):
    return activity.stage(
        Actor.for_user(account.user),
        account,
        "wealthsimple",
        "wealthsimple_activity",
        list(rows),
        "a" * 64,
        **kwargs,
    )


def save(account, row, batch=None):
    """Saves `row` to the account's ledger as an import would."""
    return InvestmentTransaction.objects.create(
        user=account.user,
        account=account,
        plaid_investment_transaction_id=activity.fingerprint("wealthsimple", row),
        date=row.date,
        type=row.type,
        amount=row.amount,
        currency=row.currency,
        import_batch=batch,
    )


# Fingerprints


def test_fingerprints_are_stable_and_tell_rows_apart():
    key = activity.fingerprint("wealthsimple", buy())
    assert key.startswith("import:") and len(key) == len("import:") + 64
    # Trailing zeros and the symbol's case don't matter.
    assert (
        activity.fingerprint("wealthsimple", buy(quantity=Decimal("10.000"), symbol="xeqt")) == key
    )
    assert activity.fingerprint("qtrade", buy()) != key
    # Disnat's same-day dividends differ only by settlement date (wealth-sleuth's reason).
    assert activity.fingerprint("wealthsimple", buy(settlement_date=DAY)) != key
    assert activity.fingerprint("wealthsimple", buy(amount=Decimal("-305.01"))) != key


# Staging


def test_stage_creates_an_activity_batch_with_pending_rows(alice, tfsa):
    batch = stage(tfsa, buy(), deposit(date=DAY - timedelta(days=5)), skipped=2)
    assert batch.kind == BatchKind.INVESTMENT_ACTIVITY and batch.status == BatchStatus.PARSED
    assert (batch.row_count, batch.skipped_count) == (2, 2)
    assert (batch.first_date, batch.last_date) == (DAY - timedelta(days=5), DAY)
    first, second = batch.investment_rows.all()
    assert (first.symbol, first.quantity, first.amount) == ("XEQT", Decimal("10"), Decimal("-305"))
    assert not first.is_contribution and second.is_contribution
    assert not first.is_duplicate and not second.is_duplicate
    assert not InvestmentTransaction.objects.exists()  # nothing saved before confirm


def test_rows_already_in_the_ledger_or_repeated_in_the_file_are_duplicates(alice, tfsa):
    save(tfsa, buy())
    batch = stage(tfsa, buy(), deposit(), deposit())
    assert [row.is_duplicate for row in batch.investment_rows.all()] == [True, False, True]


def test_duplicates_are_per_account(alice, tfsa):
    other = banking_services.create_account(Actor.for_user(alice), name="RRSP", type="rrsp")
    save(other, buy())
    assert not stage(tfsa, buy()).investment_rows.get().is_duplicate


def test_identifiers_are_stripped_from_text(alice, tfsa):
    row = stage(
        tfsa, buy(description="Bought XEQT for account 4520123412341234", name="ETF  fund")
    ).investment_rows.get()
    assert "4520123412341234" not in row.description and row.name == "ETF fund"


def test_withdrawals_and_non_registered_deposits_are_not_contributions(alice, tfsa):
    cash = banking_services.create_account(
        Actor.for_user(alice), name="Margin", type="non_registered"
    )
    assert not stage(tfsa, deposit(amount=Decimal("-50"))).investment_rows.get().is_contribution
    assert not stage(cash, deposit()).investment_rows.get().is_contribution


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (
            lambda alice: banking_services.create_account(
                Actor.for_user(alice), name="Chq", type="chequing"
            ),
            "investment account",
        ),
    ],
)
def test_activity_needs_an_investment_account(alice, make, message):
    with pytest.raises(ValidationError, match=message):
        stage(make(alice), buy())


def test_empty_and_oversized_files_are_refused(alice, tfsa):
    with pytest.raises(ValidationError, match="No activity rows"):
        stage(tfsa)
    with pytest.raises(ValidationError, match="at most 3,000"):
        stage(tfsa, *[buy()] * (activity.MAX_ROWS + 1))


def test_another_user_cannot_stage_into_my_account_or_group(alice, bob, tfsa):
    with pytest.raises(PermissionDenied):
        activity.stage(
            Actor.for_user(bob), tfsa, "wealthsimple", "wealthsimple_activity", [buy()], "a" * 64
        )
    bobs = banking_services.create_account(Actor.for_user(bob), name="TFSA", type="tfsa")
    group = stage(tfsa, buy()).group
    with pytest.raises(ValidationError, match="your own imports"):
        stage(bobs, buy(), group=group)
    assert not PendingInvestmentRow.objects.filter(user=bob).exists()


# Discard, purge and undo


def test_discard_deletes_the_pending_rows(alice, tfsa):
    batch = stage(tfsa, buy(description="secret note"))
    services.discard_batch(Actor.for_user(alice), batch)
    assert not PendingInvestmentRow.objects.exists()
    assert ImportBatch.objects.get().status == BatchStatus.DISCARDED


def test_stale_activity_batches_are_purged(alice, tfsa):
    stage(tfsa, buy())
    services.purge_stale_batches(Actor.system(), alice, timezone.now() + timedelta(seconds=1))
    assert not PendingInvestmentRow.objects.exists()


def test_undo_deletes_the_batchs_investment_transactions(alice, tfsa):
    batch = stage(tfsa, buy())
    batch.investment_rows.all().delete()
    batch.status = BatchStatus.COMMITTED
    batch.save()
    save(tfsa, buy(), batch)
    kept = save(tfsa, deposit())  # not from this file
    services.undo_batch(Actor.for_user(alice), batch)
    assert list(InvestmentTransaction.objects.all()) == [kept]


# Model checks


def test_an_imported_row_belongs_to_its_files_owner_and_account(alice, bob, tfsa):
    batch = stage(tfsa, buy())
    rrsp = banking_services.create_account(Actor.for_user(alice), name="RRSP", type="rrsp")
    row = InvestmentTransaction(
        user=alice,
        account=rrsp,
        plaid_investment_transaction_id="import:x",
        date=DAY,
        type="buy",
        amount=1,
        import_batch=batch,
    )
    with pytest.raises(ValidationError, match="file's account"):
        row.full_clean()
    pending = PendingInvestmentRow(
        user=bob, batch=batch, position=0, date=DAY, type="buy", amount=1, fingerprint="import:x"
    )
    with pytest.raises(ValidationError, match="import's owner"):
        pending.full_clean()


def test_holdings_take_a_book_cost_and_a_derived_source(alice, tfsa):
    security = banking_services.manual_security(
        Actor.for_user(alice), alice, name="", ticker="XEQT", type="etf"
    )
    banking_services.replace_holdings(
        Actor.system(),
        tfsa,
        DAY,
        [
            {
                "security": security,
                "quantity": Decimal(10),
                "price": Decimal("31"),
                "value": Decimal("310.00"),
                "currency": "CAD",
                "book_cost": Decimal("305.00"),
                "source": HoldingSource.DERIVED,
            }
        ],
    )
    holding = HoldingSnapshot.objects.get()
    holding.full_clean()
    assert (holding.book_cost, holding.source) == (Decimal("305.00"), "derived")
