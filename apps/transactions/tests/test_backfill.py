from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from apps.core.audit import Actor
from apps.imports import legacy_cleaning
from apps.transactions import labels
from apps.transactions.models import MerchantLabel, MerchantRule, Transaction

from .conftest import add, category


def saved(user, account, raw, merchant=None, amount="-10", source="import"):
    """A row as cleanup v1 saved it: no counterparty hash, the old merchant by default."""
    amount = Decimal(amount)
    return Transaction.objects.create(
        user=user,
        account=account,
        date="2026-10-01",
        amount=amount,
        merchant_name=merchant or legacy_cleaning.clean_merchant(raw, amount),
        raw_description=raw,
        kind="expense",
        source=source,
    )


def run(*args):
    out = StringIO()
    call_command("backfill_merchants", *args, stdout=out)
    return out.getvalue()


def reload(row):
    return Transaction.objects.get(pk=row.pk)


@pytest.fixture
def rows(alice, chequing):
    return {
        "rogers": saved(alice, chequing, "[PR]BILL PAYMENT ROGERS, ACCT"),
        "pizza": saved(alice, chequing, "TST-PIZZA NOVA 1234 TOR"),
        "edited": saved(alice, chequing, "TST-PIZZA NOVA 1234 TOR", merchant="Friday pizza"),
        "plaid": saved(alice, chequing, "SQ *SHOP 99 TOR", merchant="Shop Inc", source="plaid"),
        "jane": saved(alice, chequing, "INTERAC E-TRANSFER SENT JANE EXAMPLE", amount="-1500"),
        "account": saved(alice, chequing, "ENBRIDGE ACCT 12-3456"),
    }


def test_rewrites_only_merchants_the_old_cleanup_made(alice, rows):
    assert rows["rogers"].merchant_name == "Bill Payment Rogers, Acct"
    run()
    merchants = {name: reload(row).merchant_name for name, row in rows.items()}
    assert merchants == {
        "rogers": "Rogers",
        "pizza": "Pizza Nova",
        "edited": "Friday pizza",
        "plaid": "Shop Inc",
        "jane": "E-transfer (sent)",
        "account": "Enbridge",
    }


def test_fills_counterparty_hashes_and_applies_labels(alice, rows):
    MerchantLabel.objects.create(
        user=alice,
        counterparty_hash=labels.counterparty_hash("Sent to Jane Example"),
        label="Rent",
    )
    run()
    jane = reload(rows["jane"])
    assert jane.counterparty_hash == labels.counterparty_hash("Sent to Jane Example")
    assert jane.merchant_name == "Rent"
    assert reload(rows["pizza"]).counterparty_hash == ""


def test_restrips_stored_bank_text(rows):
    run()
    row = reload(rows["account"])
    assert row.raw_description == "ENBRIDGE ACCT"
    assert row.description_hash


def test_copies_rules_to_the_new_names(alice, rows):
    MerchantRule.objects.create(
        user=alice,
        merchant_key="bill payment rogers, acct",
        category=category(alice, "Phone & internet"),
    )
    run()
    rule = MerchantRule.objects.get(merchant_key="rogers")
    assert rule.category == category(alice, "Phone & internet")


def test_dry_run_saves_nothing_and_a_second_run_finds_nothing(alice, rows):
    before = {row.pk: reload(row).merchant_name for row in rows.values()}
    out = run("--dry-run")
    assert "Would change: 3 merchant(s)" in out
    assert {row.pk: reload(row).merchant_name for row in rows.values()} == before
    run()
    assert run().startswith("Changed: 0 merchant(s), 0 bank description(s), 0 counterparty")


def test_output_never_names_anyone(rows):
    out = run()
    assert "jane" not in out.casefold() and "rogers" not in out.casefold()


def test_manual_rows_and_other_users(alice, bob, chequing, rows):
    manual = add(alice, chequing, merchant="Bill Payment Rogers, Acct")
    from apps.banking import services as banking

    bob_account = banking.create_account(Actor.for_user(bob), name="B", type="chequing")
    bobs = saved(bob, bob_account, "TST-PIZZA NOVA 1234 TOR")
    run("--email", "ALICE@example.com")
    assert reload(manual).merchant_name == "Bill Payment Rogers, Acct"
    assert reload(bobs).merchant_name == "Pizza Nova 1234 Tor"
    with pytest.raises(CommandError):
        run("--email", "nobody@example.com")
