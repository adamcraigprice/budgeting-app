from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.banking import networth
from apps.banking.models import Account, BalanceSnapshot, HoldingSnapshot, Security
from apps.insights.charts import month_containing, months_ending

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 24)


@pytest.fixture
def account(alice):
    def make(type="chequing", currency="CAD", user=alice, **kwargs):
        name = kwargs.pop("name", type.title())
        return Account.objects.create(user=user, name=name, type=type, currency=currency, **kwargs)

    return make


def balance(account, day, amount):
    return BalanceSnapshot.objects.create(
        user=account.user,
        account=account,
        date=day,
        balance=Decimal(amount),
        currency=account.currency,
    )


def holding(account, day, value, type="etf", currency="CAD", cash=False, ticker="XEQT"):
    security, _ = Security.objects.get_or_create(
        user=account.user,
        plaid_security_id=ticker,
        defaults={"ticker": ticker, "type": type, "is_cash_equivalent": cash},
    )
    return HoldingSnapshot.objects.create(
        user=account.user,
        account=account,
        date=day,
        security=security,
        quantity=Decimal(1),
        value=Decimal(value),
        currency=currency,
    )


def months(today=TODAY, count=12):
    return months_ending(month_containing(today), count)


class TestSummary:
    def test_adds_assets_and_subtracts_debt(self, alice, account):
        balance(account("chequing"), date(2026, 10, 1), "1500.00")
        balance(account("tfsa"), date(2026, 9, 30), "10000.00")
        balance(account("credit_card"), date(2026, 10, 20), "400.50")
        result = networth.summary(alice, TODAY)
        assert (result.assets, result.debt, result.total) == (
            Decimal("11500.00"),
            Decimal("400.50"),
            Decimal("11099.50"),
        )
        assert [(g.label, g.total) for g in result.groups] == [
            ("Cash", Decimal("1500.00")),
            ("Registered", Decimal("10000.00")),
            ("Debt", Decimal("400.50")),
        ]

    def test_uses_the_newest_balance_on_or_before_the_day(self, alice, account):
        chequing = account()
        balance(chequing, date(2026, 9, 1), "100.00")
        balance(chequing, date(2026, 10, 1), "200.00")
        balance(chequing, date(2026, 11, 1), "999.00")  # after the day
        [line] = networth.summary(alice, TODAY).groups[0].accounts
        assert (line.balance, line.balance_date, line.cad) == (
            Decimal("200.00"),
            date(2026, 10, 1),
            Decimal("200.00"),
        )

    def test_leaves_out_archived_and_excluded_accounts(self, alice, account):
        balance(account(archived=True), TODAY, "1000.00")
        balance(account(include_in_net_worth=False), TODAY, "2000.00")
        balance(account(name="Kept"), TODAY, "5.00")
        result = networth.summary(alice, TODAY)
        assert result.total == Decimal("5.00")
        assert [line.account.name for g in result.groups for line in g.accounts] == ["Kept"]

    def test_an_account_without_a_balance_is_listed_but_not_counted(self, alice, account):
        account(name="New")
        result = networth.summary(alice, TODAY)
        assert result.total == 0 and not result.has_data
        assert result.groups[0].accounts[0].balance is None

    def test_usd_counts_at_the_rate_of_the_day_valued(self, alice, account, usd_rates, valet_down):
        usd_rates({date(2026, 6, 1): "1.30", date(2026, 10, 23): "1.40"})
        balance(account("non_registered", "USD"), date(2026, 6, 1), "1000.00")
        result = networth.summary(alice, TODAY)
        assert result.total == Decimal("1400.00")  # Friday's rate on Saturday, not June's

    def test_usd_without_a_rate_is_left_out_and_counted(self, alice, account, valet_down):
        balance(account("savings", "USD"), TODAY, "1000.00")
        balance(account(), TODAY, "10.00")
        result = networth.summary(alice, TODAY)
        assert (result.total, result.unconverted) == (Decimal("10.00"), 1)

    def test_negative_net_worth(self, alice, account):
        balance(account("loan"), TODAY, "20000.00")
        balance(account(), TODAY, "500.00")
        assert networth.summary(alice, TODAY).total == Decimal("-19500.00")

    def test_only_the_users_accounts(self, alice, bob, account):
        balance(account(user=bob), TODAY, "777.00")
        assert networth.summary(alice, TODAY).groups == []


class TestOverTime:
    def test_month_ends_carry_the_latest_balance_forward(self, alice, account):
        chequing = account()
        balance(chequing, date(2026, 7, 15), "100.00")
        balance(chequing, date(2026, 9, 30), "300.00")
        card = account("credit_card")
        balance(card, date(2026, 10, 2), "50.00")
        result = networth.over_time(alice, months(), TODAY)
        assert result.days[-1] == TODAY  # this month is valued today
        assert result.days[-2] == date(2026, 9, 30)
        assert result.net_worth[:8] == [None] * 8  # Nov 2025 to Jun 2026: nothing yet
        assert result.net_worth[8:] == [
            Decimal("100.00"),  # July
            Decimal("100.00"),
            Decimal("300.00"),
            Decimal("250.00"),  # October: the card's debt
        ]
        series = {s.name: s.amounts[-1] for s in result.series}
        assert series == {"Cash": Decimal("300.00"), "Debt": Decimal("-50.00")}

    def test_spans_after_today_are_left_out(self, alice, account):
        balance(account(), date(2026, 10, 1), "10.00")
        result = networth.over_time(alice, months(date(2027, 1, 1)), TODAY)
        assert len(result.spans) == 9 and result.days[-1] == TODAY

    def test_usd_converts_at_each_month_end(self, alice, account, usd_rates, valet_down):
        usd_rates(
            {date(2026, 8, 31): "1.30", date(2026, 9, 30): "1.35", date(2026, 10, 23): "1.40"}
        )
        balance(account("rrsp", "USD"), date(2026, 8, 31), "100.00")
        result = networth.over_time(alice, months(), TODAY)
        assert result.net_worth[-3:] == [Decimal("130.00"), Decimal("135.00"), Decimal("140.00")]

    def test_no_balances(self, alice, account):
        account()
        result = networth.over_time(alice, months(), TODAY)
        assert not result.has_data and len(result.net_worth) == 12


class TestAllocation:
    def test_latest_holdings_by_type_and_balance_only_accounts(self, alice, account):
        tfsa = account("tfsa")
        holding(tfsa, date(2026, 9, 1), "999.00")  # older snapshot, ignored
        holding(tfsa, date(2026, 10, 20), "600.00")
        holding(tfsa, date(2026, 10, 20), "100.00", type="cash", ticker="CASH")
        holding(tfsa, date(2026, 10, 20), "50.00", type="mutual_fund", cash=True, ticker="MMF")
        manual = account("rrsp", name="Manual RRSP")
        balance(manual, date(2026, 10, 1), "250.00")
        balance(account(), TODAY, "5000.00")  # cash accounts aren't investments
        result = networth.allocation(alice, TODAY)
        assert result.total == Decimal("1000.00")
        assert [(p.name, p.amount, p.share) for p in result.parts] == [
            ("ETF", Decimal("600.00"), Decimal("60.0")),
            ("Balance only", Decimal("250.00"), Decimal("25.0")),
            ("Cash", Decimal("150.00"), Decimal("15.0")),  # a cash equivalent counts as cash
        ]

    def test_usd_holdings_convert_at_the_snapshot_date(self, alice, account, usd_rates, valet_down):
        usd_rates({date(2026, 10, 20): "1.25"})
        holding(account("non_registered"), date(2026, 10, 20), "100.00", currency="USD")
        assert networth.allocation(alice, TODAY).total == Decimal("125.00")

    def test_excluded_accounts_are_left_out(self, alice, account):
        holding(account("tfsa", archived=True), TODAY, "100.00")
        holding(account("tfsa", include_in_net_worth=False), TODAY, "100.00")
        assert networth.allocation(alice, TODAY).parts == []


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args: TODAY)


class TestPage:
    def test_shows_total_groups_and_accounts(self, signed_in, account, today):
        balance(account(), date(2026, 10, 1), "1500.00")
        balance(account("credit_card", name="Visa"), date(2026, 10, 1), "500.00")
        html = signed_in.get(reverse("net_worth")).content.decode()
        assert "<dt>Net worth today</dt><dd>$1,000.00</dd>" in html
        assert '<td class="num">−$500.00</td>' in html  # debt in By type
        assert "$500.00 owed" in html
        assert f'data-url="{reverse("chart_net_worth")}"' in html
        assert 'src="/static/js/charts.js"' in html
        assert '<td>October 2026</td><td>Oct 24, 2026</td><td class="num">$1,000.00</td>' in html

    def test_negative_total(self, signed_in, account, today):
        balance(account("loan"), TODAY, "100.00")
        html = signed_in.get(reverse("net_worth")).content.decode()
        assert '<dd class="over nowrap">−$100.00</dd>' in html

    def test_empty(self, signed_in):
        html = signed_in.get(reverse("net_worth")).content.decode()
        assert "No balances to add up yet." in html

    def test_says_which_accounts_have_no_balance_yet(self, signed_in, account, today):
        silent = account(name="BMO chequing")
        add = reverse("balance_create", kwargs={"pk": silent.pk})
        # On its own there's no total yet, so the balance is what to add, not an account.
        html = signed_in.get(reverse("net_worth")).content.decode()
        assert "No balances to add up yet. Add one" in html and add in html
        balance(account("savings"), date(2026, 10, 1), "793.30")
        html = signed_in.get(reverse("net_worth")).content.decode()
        assert "BMO chequing has no balance yet, so it isn't counted here." in html and add in html
        html = signed_in.get(reverse("home")).content.decode()
        assert "without BMO chequing, which has no balance yet." in html and add in html

    def test_in_the_sidebar(self, signed_in):
        html = signed_in.get(reverse("net_worth")).content.decode()
        assert f'href="{reverse("net_worth")}" aria-current="page"' in html

    def test_only_your_accounts(self, signed_in, bob, account, today):
        balance(account(user=bob, name="Bob's"), TODAY, "777.00")
        html = signed_in.get(reverse("net_worth")).content.decode()
        assert "777.00" not in html and "Bob" not in html

    def test_anonymous_is_sent_to_sign_in(self, client):
        assert client.get(reverse("net_worth")).status_code == 302


class TestApi:
    def test_net_worth_json(self, signed_in, account, today):
        balance(account(), date(2026, 9, 30), "100.00")
        balance(account("credit_card"), date(2026, 10, 1), "25.00")
        data = signed_in.get(reverse("chart_net_worth"), {"month": "2026-10"}).json()
        assert data["months"][-1] == "2026-10" and len(data["months"]) == 12
        assert data["net_worth"][-2:] == ["100.00", "75.00"]
        assert data["net_worth"][0] is None
        assert data["series"] == [
            {"name": "Cash", "color": "teal", "amounts": ["0.00"] * 10 + ["100.00", "100.00"]},
            {"name": "Debt", "color": "red", "amounts": ["0.00"] * 11 + ["-25.00"]},
        ]
        assert data["unconverted"] == 0

    def test_allocation_json(self, signed_in, account, today):
        holding(account("tfsa"), date(2026, 10, 20), "40.00")
        data = signed_in.get(reverse("chart_allocation")).json()
        assert data == {
            "day": "2026-10-24",
            "total": "40.00",
            "parts": [{"name": "ETF", "color": "indigo", "amount": "40.00", "share": "100.0"}],
            "unconverted": 0,
        }

    def test_allocation_at_a_past_month_end(self, signed_in, account, today):
        tfsa = account("tfsa")
        holding(tfsa, date(2026, 9, 15), "10.00")
        holding(tfsa, date(2026, 10, 20), "40.00")
        data = signed_in.get(reverse("chart_allocation"), {"month": "2026-09"}).json()
        assert (data["day"], data["total"]) == ("2026-09-30", "10.00")

    @pytest.mark.parametrize("name", ["chart_net_worth", "chart_allocation"])
    def test_bad_month(self, signed_in, name):
        assert signed_in.get(reverse(name), {"month": "2026-13"}).status_code == 400

    @pytest.mark.parametrize("name", ["chart_net_worth", "chart_allocation"])
    def test_anonymous_and_post_refused(self, client, signed_in, name):
        assert signed_in.post(reverse(name)).status_code == 405
        client.logout()
        assert client.get(reverse(name)).status_code in (401, 403)

    def test_only_your_numbers(self, signed_in, bob, account, today):
        balance(account(user=bob), TODAY, "777.00")
        holding(account("tfsa", user=bob), TODAY, "888.00")
        assert signed_in.get(reverse("chart_net_worth")).json()["series"] == []
        assert signed_in.get(reverse("chart_allocation")).json()["parts"] == []
