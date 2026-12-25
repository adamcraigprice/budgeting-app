from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.banking import services
from apps.banking.models import Account, BalanceSnapshot
from apps.core.audit import Actor


@pytest.fixture
def account(alice):
    return services.create_account(
        Actor.for_user(alice),
        name="Everyday chequing",
        type="chequing",
        opening_balance=Decimal("1200.00"),
        balance_date=date(2026, 10, 1),
    )


def test_list_shows_only_my_active_accounts(client, alice, bob, account):
    services.create_account(Actor.for_user(bob), name="Bob savings", type="savings")
    archived = services.create_account(Actor.for_user(alice), name="Old card", type="credit_card")
    services.set_archived(Actor.for_user(alice), archived, True)
    client.force_login(alice)

    page = client.get(reverse("account_list")).content.decode()
    assert "Everyday chequing" in page and "$1,200.00" in page
    assert "Bob savings" not in page and "Old card" not in page
    assert "Show archived accounts (1)" in page

    page = client.get(reverse("account_list") + "?archived=1").content.decode()
    assert "Old card" in page and "Bob savings" not in page


def test_list_requires_login(client):
    response = client.get(reverse("account_list"))
    assert response.status_code == 302


def test_create_with_opening_balance(client, alice):
    client.force_login(alice)
    response = client.post(
        reverse("account_create"),
        {
            "name": "Visa",
            "type": "credit_card",
            "currency": "CAD",
            "last4": "4321",
            "include_in_net_worth": "on",
            "opening_balance": "450.00",
            "balance_date": "2026-10-20",
        },
    )
    account = Account.objects.get(user=alice)
    assert response.status_code == 302 and response.url == account.get_absolute_url()
    assert (account.name, account.last4, account.is_debt) == ("Visa", "4321", True)
    assert account.balances.get().balance == Decimal("450.00")
    page = client.get(account.get_absolute_url()).content.decode()
    assert "$450.00 owed" in page


def test_create_rejects_a_full_card_number(client, alice):
    client.force_login(alice)
    response = client.post(
        reverse("account_create"),
        {"name": "Visa 4520123456789012", "type": "credit_card", "currency": "CAD"},
    )
    assert response.status_code == 200
    assert "account or card numbers" in response.content.decode()
    assert not Account.objects.exists()


def test_edit(client, alice, account):
    client.force_login(alice)
    response = client.post(
        reverse("account_update", args=[account.pk]),
        {"name": "Main chequing", "type": "chequing", "currency": "CAD", "notes": "Payroll"},
    )
    assert response.status_code == 302
    account.refresh_from_db()
    assert (account.name, account.notes, account.include_in_net_worth) == (
        "Main chequing",
        "Payroll",
        False,
    )


def test_edit_cannot_change_currency_with_balances(client, alice, account):
    client.force_login(alice)
    response = client.post(
        reverse("account_update", args=[account.pk]),
        {"name": "Everyday chequing", "type": "chequing", "currency": "USD"},
    )
    assert response.status_code == 200
    assert "can&#x27;t change" in response.content.decode()
    account.refresh_from_db()
    assert account.currency == "CAD"


def test_edit_keeps_a_plaid_accounts_currency(client, alice):
    account = Account.objects.create(user=alice, name="Linked", type="chequing", source="plaid")
    client.force_login(alice)
    url = reverse("account_update", args=[account.pk])
    assert "Set by Plaid." in client.get(url).content.decode()
    response = client.post(url, {"name": "Renamed", "type": "savings", "currency": "USD"})
    assert response.status_code == 302
    account.refresh_from_db()
    assert (account.name, account.type, account.currency) == ("Renamed", "savings", "CAD")


def test_plaid_accounts_show_their_link(client, alice):
    Account.objects.create(user=alice, name="Gone", type="chequing", source="plaid")
    client.force_login(alice)
    page = client.get(reverse("account_list")).content.decode()
    assert "Plaid, disconnected" in page


def test_archive_then_restore(client, alice, account):
    client.force_login(alice)
    url = reverse("account_archive", args=[account.pk])
    assert "Archive Everyday chequing?" in client.get(url).content.decode()
    assert client.post(url).url == reverse("account_list")
    account.refresh_from_db()
    assert account.archived
    assert client.post(url).url == account.get_absolute_url()
    account.refresh_from_db()
    assert not account.archived


def test_update_balance(client, alice, account):
    client.force_login(alice)
    url = reverse("balance_create", args=[account.pk])
    client.post(url, {"date": "2026-10-01", "balance": "1300.00"})
    client.post(url, {"date": "2026-10-15", "balance": "-25.10"})
    balances = {b.date.day: b.balance for b in account.balances.all()}
    assert balances == {1: Decimal("1300.00"), 15: Decimal("-25.10")}
    page = client.get(account.get_absolute_url()).content.decode()
    assert page.index("2026") < page.index("−$25.10") < page.index("1,300.00")


def test_delete_balance(client, alice, account):
    client.force_login(alice)
    snapshot = account.balances.get()
    url = reverse("balance_delete", args=[snapshot.pk])
    assert client.post(url).url == account.get_absolute_url()
    assert not BalanceSnapshot.objects.exists()


def test_another_user_cannot_add_a_balance(client, bob, account):
    client.force_login(bob)
    url = reverse("balance_create", args=[account.pk])
    assert client.post(url, {"date": "2026-10-02", "balance": "1"}).status_code == 404
    assert account.balances.count() == 1


@pytest.fixture
def tfsa(alice):
    return services.create_account(Actor.for_user(alice), name="TFSA", type="tfsa")


def add_security(user, plaid_security_id, ticker):
    return services.save_security(
        Actor.system(), user, plaid_security_id, name=f"{ticker} fund", ticker=ticker, type="etf"
    )


def test_investment_account_shows_its_latest_holdings(client, alice, tfsa, usd_rates, valet_down):
    usd_rates({date(2026, 10, 1): "1.3755"})
    vfv = add_security(alice, "sec-1", "VFV.TO")
    xeqt = add_security(alice, "sec-2", "XEQT.TO")
    actor = Actor.system()

    def holding(security, value, currency="CAD"):
        return {
            "security": security,
            "quantity": Decimal("2.5"),
            "price": Decimal("10.125"),
            "value": Decimal(value),
            "currency": currency,
        }

    services.replace_holdings(actor, tfsa, date(2026, 10, 1), [holding(xeqt, "999")])
    services.replace_holdings(
        actor,
        tfsa,
        date(2026, 10, 2),
        [
            holding(vfv, "100.10"),
            holding(xeqt, "50.05"),
            holding(add_security(alice, "s3", "SPY"), 20, "USD"),
        ],
    )
    client.force_login(alice)
    response = client.get(reverse("account_detail", args=[tfsa.pk]))
    holdings = list(response.context["holdings"])
    assert [row.security.ticker for row in holdings] == ["VFV.TO", "XEQT.TO", "SPY"]
    assert response.context["holdings_date"] == date(2026, 10, 2)
    assert response.context["holdings_totals"] == [
        ("CAD", Decimal("150.15"), None),
        ("USD", Decimal("20.00"), Decimal("27.51")),  # at the 1 October rate
    ]
    page = response.content.decode()
    assert "$150.15" in page and "2.5" in page and "10.125" in page
    assert "≈ $27.51" in page
    # The older snapshot isn't listed (the Returns card may use it as the opening value).
    assert "999" not in page.split("<h2>Holdings</h2>", 1)[1]


def test_contributions_this_year_and_recent_activity(client, alice, tfsa):
    actor = Actor.system()
    today = timezone.localdate()
    services.save_investment_transaction(
        actor,
        tfsa,
        "inv-1",
        date=today,
        type="cash",
        subtype="contribution",
        amount=Decimal(500),
        is_contribution=True,
        description="Contribution",
    )
    services.save_investment_transaction(
        actor,
        tfsa,
        "inv-2",
        date=today.replace(year=today.year - 1),
        type="cash",
        subtype="contribution",
        amount=Decimal(300),
        is_contribution=True,
    )
    services.save_investment_transaction(
        actor,
        tfsa,
        "inv-3",
        date=today,
        type="buy",
        amount=Decimal("-450.00"),
        quantity=Decimal(3),
        security=add_security(alice, "sec-1", "VFV.TO"),
    )
    client.force_login(alice)
    response = client.get(reverse("account_detail", args=[tfsa.pk]))
    assert response.context["contributions"] == [("CAD", Decimal(500))]
    assert len(response.context["investment_transactions"]) == 3
    page = response.content.decode()
    assert f"Contributions in this account's investment activity in {today.year}" in page
    assert "Contribution</span>" in page and "VFV.TO" in page
    earliest = today.replace(year=today.year - 1)
    assert response.context["activity_since"] == earliest
    assert "from Plaid or imported activity files) from" in page
    assert "counted from this account's transactions" not in page


def test_cash_accounts_show_no_investment_sections(client, alice, account):
    client.force_login(alice)
    page = client.get(reverse("account_detail", args=[account.pk])).content.decode()
    assert "Holdings" not in page and "Investment activity" not in page


def test_plaid_balances_are_labelled(client, alice, account):
    services.record_balance(Actor.system(), account, date(2026, 10, 2), Decimal(5), "plaid")
    client.force_login(alice)
    page = client.get(reverse("account_detail", args=[account.pk])).content.decode()
    assert '<span class="badge">Plaid</span>' in page


def test_usd_balances_show_a_cad_equivalent_at_their_date(client, alice, usd_rates, valet_down):
    usd_rates({date(2026, 10, 1): "1.40", date(2026, 10, 2): "1.30"})
    usd = Account.objects.create(user=alice, name="US savings", type="savings", currency="USD")
    cad = Account.objects.create(user=alice, name="Chequing", type="chequing")
    actor = Actor.system()
    services.record_balance(actor, usd, date(2026, 10, 1), Decimal("100.00"))
    services.record_balance(actor, usd, date(2026, 10, 3), Decimal("200.00"))
    services.record_balance(actor, cad, date(2026, 10, 3), Decimal("50.00"))
    client.force_login(alice)

    page = client.get(reverse("account_list")).content.decode()
    assert page.count("≈") == 1  # the CAD account shows no equivalent
    assert "$260.00" in page  # the newest balance at Friday 2 October's rate

    response = client.get(reverse("account_detail", args=[usd.pk]))
    assert [(s.balance, s.balance_cad) for s in response.context["balances"]] == [
        (Decimal("200.00"), Decimal("260.00")),
        (Decimal("100.00"), Decimal("140.00")),
    ]


def test_usd_balances_without_a_rate_show_only_usd(client, alice, valet_down):
    usd = Account.objects.create(user=alice, name="US savings", type="savings", currency="USD")
    services.record_balance(Actor.system(), usd, date(2026, 10, 1), Decimal("100.00"))
    client.force_login(alice)
    page = client.get(reverse("account_list")).content.decode()
    assert "$100.00 USD" in page and "≈" not in page
    response = client.get(reverse("account_detail", args=[usd.pk]))
    assert response.context["balances"][0].balance_cad is None


@pytest.fixture
def plaid_tfsa(alice):
    from apps.plaid_sync.tests.conftest import make_credentials, make_item

    item = make_item(make_credentials(alice))
    account = services.create_account(Actor.for_user(alice), name="TFSA", type="tfsa")
    account.plaid_item = item
    account.plaid_account_id = "acc-tfsa"
    account.source = "plaid"
    account.institution_name = "CIBC"
    account.save()
    return account


@pytest.mark.parametrize(
    ("status", "message"),
    [
        ("unavailable", "CIBC doesn't share holdings through Plaid"),
        ("unknown", "They arrive when this account syncs"),
        ("ok", "They arrive when this account syncs"),
    ],
)
def test_empty_holdings_explain_why(client, alice, plaid_tfsa, status, message):
    plaid_tfsa.plaid_item.holdings_status = status
    plaid_tfsa.plaid_item.save()
    client.force_login(alice)
    page = client.get(plaid_tfsa.get_absolute_url()).content.decode()
    assert message in page


def test_unavailable_status_hides_nothing_when_holdings_exist(client, alice, plaid_tfsa):
    plaid_tfsa.plaid_item.holdings_status = "unavailable"
    plaid_tfsa.plaid_item.save()
    xeqt = add_security(alice, "sec-x", "XEQT.TO")
    services.replace_holdings(
        Actor.system(),
        plaid_tfsa,
        date(2026, 10, 1),
        [
            {
                "security": xeqt,
                "quantity": Decimal(1),
                "price": None,
                "value": Decimal(5),
                "currency": "CAD",
            }
        ],
    )
    client.force_login(alice)
    page = client.get(plaid_tfsa.get_absolute_url()).content.decode()
    assert "XEQT.TO" in page and "doesn't share holdings" not in page


@pytest.mark.parametrize("day", ["2099-01-01", "0026-12-20"])
def test_a_balance_on_a_mistyped_date_is_refused(client, alice, day):
    client.force_login(alice)
    data = {"name": "Wallet", "type": "other", "currency": "CAD"}
    data |= {"opening_balance": "20.00", "balance_date": day}
    page = client.post(reverse("account_create"), data).content.decode()
    assert "hasn&#x27;t come yet" in page or "Check the year." in page
    assert not Account.objects.exists()
