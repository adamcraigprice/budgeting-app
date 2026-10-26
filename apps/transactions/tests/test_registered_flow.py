"""Transaction.registered_flow: how a TFSA, FHSA or RRSP row counts toward contribution room."""

import importlib
from datetime import date
from decimal import Decimal

import pytest
from django.apps import apps as global_apps
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse

from apps.banking import services as banking
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.transactions import services
from apps.transactions.models import Transaction

from .conftest import add, category


@pytest.fixture
def tfsa(alice):
    return banking.create_account(Actor.for_user(alice), name="TFSA", type="tfsa")


def flow(row):
    return Transaction.objects.get(pk=row.pk).registered_flow


def test_money_in_is_a_contribution_and_out_a_withdrawal(alice, tfsa, chequing):
    assert flow(add(alice, tfsa, "Deposit", "500.00")) == "contribution"
    assert flow(add(alice, tfsa, "Withdrawal", "-200.00")) == "withdrawal"
    assert flow(add(alice, chequing, "Pay", "2000.00")) == "none"


def test_income_category_rows_are_neither(alice, tfsa):
    interest = add(
        alice, tfsa, "Interest", "3.10", category=category(alice, "Interest & dividends")
    )
    assert flow(interest) == "none"


def test_transfer_between_two_accounts_of_the_same_type_is_neither(alice, tfsa, chequing):
    other = banking.create_account(Actor.for_user(alice), name="TFSA 2", type="tfsa")
    out = add(alice, tfsa, "Move", "-1000.00")
    into = add(alice, other, "Move", "1000.00")
    services.mark_transfer(Actor.for_user(alice), out, pair=into)
    assert (flow(out), flow(into)) == ("none", "none")
    # From chequing into the TFSA is still a contribution, transfer or not.
    paid = add(alice, chequing, "To TFSA", "-300.00")
    put = add(alice, tfsa, "From chequing", "300.00")
    services.mark_transfer(Actor.for_user(alice), paid, pair=put)
    assert (flow(paid), flow(put)) == ("none", "contribution")
    # Unlinking gives the automatic rule back.
    services.unmark_transfer(Actor.for_user(alice), Transaction.objects.get(pk=out.pk))
    assert (flow(out), flow(into)) == ("withdrawal", "contribution")


def test_the_users_pick_sticks_and_auto_hands_it_back(alice, tfsa):
    row = add(alice, tfsa, "Transfer in from another bank", "5000.00")
    services.set_registered_flow(Actor.for_user(alice), row, "none")
    row.refresh_from_db()
    assert (row.registered_flow, row.registered_flow_set_by_user) == ("none", True)
    services.update_transaction(Actor.for_user(alice), row, notes="From my old bank")
    services.recategorize(Actor.for_user(alice), row, None)
    assert flow(row) == "none"
    event = AuditEvent.objects.for_user(alice).filter(object_id=row.pk).order_by("-created_at")
    assert any("registered_flow" in (e.changes or {}) for e in event)
    services.set_registered_flow(Actor.for_user(alice), row, services.AUTO_FLOW)
    row.refresh_from_db()
    assert (row.registered_flow, row.registered_flow_set_by_user) == ("contribution", False)


def test_set_registered_flow_checks_the_account_choice_and_owner(alice, bob, tfsa, chequing):
    with pytest.raises(ValidationError):
        services.set_registered_flow(Actor.for_user(alice), add(alice, chequing), "contribution")
    row = add(alice, tfsa, "Deposit", "10.00")
    with pytest.raises(ValidationError):
        services.set_registered_flow(Actor.for_user(alice), row, "bogus")
    with pytest.raises(PermissionDenied):
        services.set_registered_flow(Actor.for_user(bob), row, "none")


def test_changing_an_accounts_type_works_flows_out_again(alice, tfsa):
    actor = Actor.for_user(alice)
    savings = banking.create_account(actor, name="Savings", type="savings")
    row = add(alice, savings, "Deposit", "100.00")
    picked = add(alice, tfsa, "Deposit", "50.00")
    services.set_registered_flow(actor, picked, "none")
    assert flow(row) == "none"
    banking.update_account(actor, savings, type="tfsa")
    assert flow(row) == "contribution"
    banking.update_account(actor, tfsa, type="chequing")
    picked.refresh_from_db()
    assert (picked.registered_flow, picked.registered_flow_set_by_user) == ("none", False)


def test_imported_rows_get_a_flow_too(alice, tfsa):
    from apps.imports import services as imports

    data = b"date,transaction,description,amount,balance\n2026-10-01,CONT,Contribution,500.00,500\n"
    batch = imports.create_batch(Actor.for_user(alice), tfsa, data)
    imports.confirm_group(Actor.for_user(alice), batch.group, {})
    assert Transaction.objects.get(account=tfsa).registered_flow == "contribution"


def test_the_flow_page_shows_and_changes_it(client, alice, tfsa, chequing):
    row = add(alice, tfsa, "Deposit", "500.00")
    client.force_login(alice)
    detail = client.get(row.get_absolute_url())
    assert b"Contribution room" in detail.content and b"worked out automatically" in detail.content
    url = reverse("transaction_registered_flow", args=[row.pk])
    page = client.get(url)
    assert page.status_code == 200 and b"now: contribution" in page.content
    response = client.post(url, {"flow": "none"})
    assert response.status_code == 302 and flow(row) == "none"
    assert b"set by you" in client.get(row.get_absolute_url()).content
    assert (
        client.get(
            reverse("transaction_registered_flow", args=[add(alice, chequing).pk])
        ).status_code
        == 404
    )
    listing = client.get(reverse("transaction_list"))
    assert listing.content.count(b'<span class="badge">Contribution</span>') == 0


def test_migration_backfills_existing_rows(alice, tfsa, chequing):
    other = banking.create_account(Actor.for_user(alice), name="TFSA 2", type="tfsa")
    rows = {
        "in": add(alice, tfsa, "Deposit", "500.00"),
        "out": add(alice, tfsa, "Withdrawal", "-20.00"),
        "interest": add(
            alice, tfsa, "Interest", "1.00", category=category(alice, "Interest & dividends")
        ),
        "move_out": add(alice, tfsa, "Move", "-40.00"),
        "move_in": add(alice, other, "Move", "40.00"),
        "cash": add(alice, chequing, "Pay", "100.00"),
    }
    services.mark_transfer(Actor.for_user(alice), rows["move_out"], pair=rows["move_in"])
    Transaction.objects.update(registered_flow="none")
    module = importlib.import_module("apps.transactions.migrations.0006_registered_flow")
    module.backfill(global_apps, None)
    assert {name: flow(row) for name, row in rows.items()} == {
        "in": "contribution",
        "out": "withdrawal",
        "interest": "none",
        "move_out": "none",
        "move_in": "none",
        "cash": "none",
    }


def test_amount_zero_is_neither(alice, tfsa):
    row = Transaction.objects.create(
        user=alice,
        account=tfsa,
        date=date(2026, 10, 1),
        amount=Decimal("0.00"),
        currency="CAD",
        merchant_name="Nothing",
        kind="income",
    )
    assert row.registered_flow == "none"
