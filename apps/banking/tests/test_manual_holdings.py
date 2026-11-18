from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.banking import networth, services
from apps.banking.models import HoldingSnapshot, HoldingSource, Security
from apps.core.audit import Actor

DAY = date(2026, 10, 2)


@pytest.fixture
def tfsa(alice):
    return services.create_account(
        Actor.for_user(alice),
        name="TFSA",
        type="tfsa",
        opening_balance=Decimal("1000.00"),
        balance_date=DAY,
    )


@pytest.fixture
def plaid_tfsa(tfsa):
    from apps.plaid_sync.tests.conftest import make_credentials, make_item

    tfsa.plaid_item = make_item(make_credentials(tfsa.user))
    tfsa.plaid_account_id = "acc-tfsa"
    tfsa.source = "plaid"
    tfsa.institution_name = "CIBC"
    tfsa.save()
    return tfsa


def row(ticker="XEQT", name="iShares Core Equity", **fields):
    return {
        "name": name,
        "ticker": ticker,
        "type": "etf",
        "quantity": Decimal("10"),
        "price": Decimal("30"),
        "value": Decimal("300.00"),
        "currency": "CAD",
        **fields,
    }


def post_rows(*rows, day=DAY):
    data = {
        "date": day.isoformat(),
        "form-TOTAL_FORMS": str(len(rows)),
        "form-INITIAL_FORMS": "0",
    }
    for i, fields in enumerate(rows):
        for key, value in {"type": "etf", "currency": "CAD", **fields}.items():
            data[f"form-{i}-{key}"] = value
    return data


# Services


def test_manual_securities_get_a_synthetic_key_and_are_reused(alice):
    actor = Actor.for_user(alice)
    first = services.manual_security(actor, alice, name="Equity  fund", ticker="xeqt", type="etf")
    assert first.is_manual and first.ticker == "XEQT" and first.name == "Equity fund"
    again = services.manual_security(actor, alice, name="Renamed", ticker="XEQT", type="equity")
    assert again.pk == first.pk
    again.refresh_from_db()
    assert (again.name, again.type) == ("Renamed", "equity")
    by_name = services.manual_security(actor, alice, name="GIC", ticker="", type="fixed_income")
    assert services.manual_security(actor, alice, name="gic", ticker="", type="cash") == by_name


def test_a_plaid_security_with_the_same_ticker_is_reused_unchanged(alice):
    plaid = services.save_security(
        Actor.system(), alice, "sec-1", name="Plaid's name", ticker="XEQT.TO", type="etf"
    )
    found = services.manual_security(
        Actor.for_user(alice), alice, name="Mine", ticker="xeqt.to", type="equity"
    )
    assert found.pk == plaid.pk
    plaid.refresh_from_db()
    assert (plaid.name, plaid.type) == ("Plaid's name", "etf")


def test_securities_are_per_user(alice, bob):
    mine = services.manual_security(Actor.for_user(alice), alice, name="", ticker="X", type="etf")
    theirs = services.manual_security(Actor.for_user(bob), bob, name="", ticker="X", type="etf")
    assert mine.pk != theirs.pk and theirs.user == bob


def test_replace_manual_holdings_replaces_the_day(alice, tfsa):
    actor = Actor.for_user(alice)
    services.replace_manual_holdings(actor, tfsa, DAY, [row(), row("VFV", "S&P 500")])
    services.replace_manual_holdings(actor, tfsa, DAY, [row(value=Decimal("310.00"))])
    rows = list(tfsa.holdings.filter(date=DAY))
    assert [(r.security.ticker, r.value, r.source) for r in rows] == [
        ("XEQT", Decimal("310.00"), HoldingSource.MANUAL)
    ]
    services.replace_manual_holdings(actor, tfsa, DAY, [])
    assert not tfsa.holdings.exists()


def test_replace_manual_holdings_refuses_the_future_and_plaid_holdings(alice, plaid_tfsa):
    actor = Actor.for_user(alice)
    with pytest.raises(ValidationError):
        services.replace_manual_holdings(
            actor, plaid_tfsa, timezone.localdate() + timedelta(days=1), [row()]
        )
    plaid_tfsa.plaid_item.holdings_status = "ok"
    plaid_tfsa.plaid_item.save()
    with pytest.raises(ValidationError):
        services.replace_manual_holdings(actor, plaid_tfsa, DAY, [row()])


def test_plaid_holdings_of_the_same_day_replace_manual_ones(alice, plaid_tfsa):
    plaid_tfsa.plaid_item.holdings_status = "unavailable"
    plaid_tfsa.plaid_item.save()
    services.replace_manual_holdings(
        Actor.for_user(alice), plaid_tfsa, DAY, [row(ticker="XEQT.TO"), row("VFV")]
    )
    xeqt = Security.objects.get(ticker="XEQT.TO")
    services.replace_holdings(
        Actor.system(),
        plaid_tfsa,
        DAY,
        [{"security": xeqt, "quantity": 1, "price": None, "value": 5, "currency": "CAD"}],
    )
    rows = list(plaid_tfsa.holdings.all())
    assert [(r.security.ticker, r.source) for r in rows] == [("XEQT.TO", HoldingSource.PLAID)]


def test_allocation_uses_a_manual_snapshot(alice, tfsa):
    services.replace_manual_holdings(
        Actor.for_user(alice),
        tfsa,
        DAY,
        [row(), row("", "Savings", type="cash", quantity=Decimal("50"), value=Decimal("50.00"))],
    )
    parts = {part.name: part.amount for part in networth.allocation(alice, DAY).parts}
    assert parts == {"ETF": Decimal("300.00"), "Cash": Decimal("50.00")}


# Views


def test_add_holdings_by_hand(client, alice, tfsa):
    client.force_login(alice)
    url = reverse("holdings_edit", args=[tfsa.pk])
    assert client.get(url).status_code == 200
    response = client.post(
        url,
        post_rows(
            {"name": "iShares Core Equity", "ticker": "XEQT", "quantity": "10", "price": "30.5"},
            {"name": "Cash", "type": "cash", "value": "45.50"},
            {},  # a blank row is left out
        ),
    )
    assert response.status_code == 302, response.context and response.context["rows"].errors
    rows = {r.security.name: r for r in tfsa.holdings.filter(date=DAY)}
    assert rows["iShares Core Equity"].value == Decimal("305.00")
    assert rows["Cash"].quantity == Decimal("45.50") and rows["Cash"].price is None
    page = client.get(tfsa.get_absolute_url()).content.decode()
    assert "entered by hand" in page and "Update holdings" in page
    # Balance 1,000.00 less 350.50 held.
    assert "649.50 CAD" in page and "cash or holdings not listed" in page


def test_the_form_starts_from_the_newest_snapshot(client, alice, tfsa):
    services.replace_manual_holdings(Actor.for_user(alice), tfsa, DAY, [row()])
    client.force_login(alice)
    url = reverse("holdings_edit", args=[tfsa.pk])
    response = client.get(url, {"date": (DAY + timedelta(days=3)).isoformat()})
    assert response.context["loaded_date"] == DAY
    rows = response.context["rows"]
    assert rows.forms[0].initial["ticker"] == "XEQT" and len(rows.forms) == 6
    assert client.get(url, {"date": "2026-01-01"}).context["loaded_date"] is None


@pytest.mark.parametrize(
    ("fields", "error"),
    [
        ({"quantity": "1"}, "Give a name or a ticker."),
        ({"ticker": "XEQT", "quantity": "1"}, "Give the value, or the quantity and price."),
        ({"ticker": "XEQT", "value": "10"}, "Give the quantity."),
        ({"name": "Acct 4520123412341234", "value": "1", "type": "cash"}, "account or card"),
    ],
)
def test_rows_are_checked(client, alice, tfsa, fields, error):
    client.force_login(alice)
    response = client.post(reverse("holdings_edit", args=[tfsa.pk]), post_rows(fields))
    assert response.status_code == 200
    assert error in response.content.decode()
    assert not tfsa.holdings.exists()


def test_the_same_security_twice_is_refused(client, alice, tfsa):
    client.force_login(alice)
    response = client.post(
        reverse("holdings_edit", args=[tfsa.pk]),
        post_rows(
            {"ticker": "xeqt", "value": "1", "quantity": "1"},
            {"ticker": "XEQT", "value": "2", "quantity": "1"},
        ),
    )
    assert "listed twice" in response.content.decode()
    assert not HoldingSnapshot.objects.exists()


def test_future_dates_are_refused(client, alice, tfsa):
    client.force_login(alice)
    tomorrow = timezone.localdate() + timedelta(days=1)
    response = client.post(
        reverse("holdings_edit", args=[tfsa.pk]),
        post_rows({"ticker": "XEQT", "quantity": "1", "value": "1"}, day=tomorrow),
    )
    assert "be dated in the future" in response.content.decode()


def test_plaid_holdings_turn_manual_entry_off(client, alice, plaid_tfsa):
    client.force_login(alice)
    url = reverse("holdings_edit", args=[plaid_tfsa.pk])
    plaid_tfsa.plaid_item.holdings_status = "unavailable"
    plaid_tfsa.plaid_item.save()
    assert "Add holdings by hand" in client.get(plaid_tfsa.get_absolute_url()).content.decode()
    assert client.get(url).status_code == 200
    plaid_tfsa.plaid_item.holdings_status = "ok"
    plaid_tfsa.plaid_item.save()
    assert "Add holdings by hand" not in client.get(plaid_tfsa.get_absolute_url()).content.decode()
    response = client.post(url, post_rows({"ticker": "XEQT", "quantity": "1", "value": "1"}))
    assert response.status_code == 302 and not plaid_tfsa.holdings.exists()


def test_cash_accounts_have_no_holdings_form(client, alice):
    chequing = services.create_account(Actor.for_user(alice), name="Chequing", type="chequing")
    client.force_login(alice)
    response = client.get(reverse("holdings_edit", args=[chequing.pk]))
    assert response.status_code == 302


def test_another_user_cannot_enter_holdings(client, bob, tfsa):
    client.force_login(bob)
    url = reverse("holdings_edit", args=[tfsa.pk])
    response = client.post(url, post_rows({"ticker": "XEQT", "quantity": "1", "value": "1"}))
    assert response.status_code == 404
    assert not HoldingSnapshot.objects.exists() and not Security.objects.exists()


def test_a_usd_holding_in_a_cad_account_converts_for_the_difference(
    client, alice, tfsa, usd_rates, valet_down
):
    usd_rates({DAY: "1.40"})
    services.replace_manual_holdings(
        Actor.for_user(alice), tfsa, DAY, [row(), row("SPY", "S&P", currency="USD")]
    )
    client.force_login(alice)
    unallocated = client.get(tfsa.get_absolute_url()).context["unallocated"]
    assert unallocated["held"] == Decimal("720.00")  # 300 + 300 USD × 1.40
    assert unallocated["difference"] == Decimal("280.00")
