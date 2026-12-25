from datetime import date

import pytest
from django.urls import reverse

from apps.banking.models import Account
from apps.insights.views import parse_month
from apps.transactions.models import Category

pytestmark = pytest.mark.django_db

API = ["chart_category_breakdown", "chart_spending_over_time", "chart_income_expenses"]


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


@pytest.fixture
def bobs_spending(bob, txn):
    account = Account.objects.create(user=bob, name="Bob's", type="chequing")
    dining = Category.objects.get(user=bob, name="Dining")
    txn("-777.00", dining, account=account, user=bob)
    txn("8888.00", Category.objects.get(user=bob, name="Pay"), account=account, user=bob)


@pytest.mark.parametrize(
    ("value", "start"),
    [("2026-10", date(2026, 10, 1)), ("2025-01", date(2025, 1, 1))],
)
def test_parse_month(value, start):
    assert parse_month(value).start == start


@pytest.mark.parametrize("value", [None, "", "2026", "2026-13", "2026-10-05", "Oct", "0001-01"])
def test_parse_month_rejects(value):
    assert parse_month(value) is None


class TestDashboard:
    def test_home_is_the_dashboard(self, signed_in, category, txn):
        txn("-30.00", category("Dining"))
        txn("2000.00", category("Pay"))
        response = signed_in.get(reverse("home"), {"month": "2026-10"})
        assert response.status_code == 200
        html = response.content.decode()
        assert "October 2026" in html
        assert "Spent $30.00 in October 2026." in html
        assert "incomeExpenses" not in html  # the income chart and table are on Trends
        assert "spendingOverTime" not in html and "incomeExpenses" not in html
        assert 'src="/static/js/charts.js"' in html
        assert f'data-url="{reverse("chart_category_breakdown")}?month=2026-10"' in html
        assert "?month=2026-09" in html and "?month=2026-11" in html

    def test_a_refund_gives_one_total_that_the_table_adds_up_to(self, signed_in, category, txn):
        txn("-300.00", category("Groceries"))
        txn("71.03", category("Shopping"))
        html = signed_in.get(reverse("home"), {"month": "2026-10"}).content.decode()
        assert "Spent $228.97 in October 2026." in html  # not $300.00 (ISSUE-706)
        assert 'Shopping</a> <small>refunded</small></td><td class="num">−$71.03</td>' in html
        assert html.count(" data-swatch ") == 1  # the chart colours its own slices only

    def test_only_refunds_in_the_month(self, signed_in, category, txn):
        txn("71.03", category("Shopping"))
        html = signed_in.get(reverse("home"), {"month": "2026-10"}).content.decode()
        assert "You had $71.03 more back than you spent in October 2026." in html

    def test_another_month_links_back_to_this_month(self, signed_in):
        response = signed_in.get(reverse("home"), {"month": "2025-03"})
        assert not response.context["is_this_month"]
        assert "March 2025" in response.content.decode()
        assert "Back to this month" in response.content.decode()

    def test_defaults_to_this_month(self, signed_in):
        response = signed_in.get(reverse("home"), {"month": "nonsense"})
        assert response.context["is_this_month"]
        assert "Back to this month" not in response.content.decode()
        assert "No spending in" in response.content.decode()

    def test_usd_rows_without_a_rate_are_named(self, signed_in, category, txn, usd, valet_down):
        txn("-30.00", category("Dining"), account=usd)
        html = signed_in.get(reverse("home"), {"month": "2026-10"}).content.decode()
        assert "1 USD transaction in October 2026 has no exchange rate yet and is left out" in html

    def test_shows_only_your_numbers(self, signed_in, bobs_spending, category, txn):
        txn("-30.00", category("Dining"))
        html = signed_in.get(reverse("home"), {"month": "2026-10"}).content.decode()
        assert "$777" not in html and "$8,888" not in html

    def test_anonymous_is_sent_to_sign_in(self, client):
        response = client.get(reverse("home"))
        assert response.status_code == 302
        assert reverse("account_login") in response["Location"]


class TestChartAPI:
    def test_category_breakdown_json(self, signed_in, category, txn):
        dining = category("Dining")
        txn("-30.00", dining)
        txn("-10.00")
        data = signed_in.get(reverse("chart_category_breakdown"), {"month": "2026-10"}).json()
        assert data == {
            "month": "2026-10",
            "label": "October 2026",
            "total": "40.00",
            "slices": [
                {
                    "name": "Dining",
                    "color": "orange",
                    "amount": "30.00",
                    "share": "75.0",
                    "url": data["slices"][0]["url"],
                },
                {
                    "name": "Uncategorized",
                    "color": "none",
                    "amount": "10.00",
                    "share": "25.0",
                    "url": data["slices"][1]["url"],
                },
            ],
            "unconverted": 0,
        }
        assert f"category={dining.pk}" in data["slices"][0]["url"]

    def test_spending_over_time_json(self, signed_in, category, txn):
        txn("-30.00", category("Dining"))
        data = signed_in.get(reverse("chart_spending_over_time"), {"month": "2026-10"}).json()
        assert data["months"][0] == "2025-11" and data["months"][-1] == "2026-10"
        assert data["labels"][-1] == "Oct 2026"
        assert data["series"] == [
            {"name": "Dining", "color": "orange", "amounts": ["0.00"] * 11 + ["30.00"]}
        ]
        assert data["unconverted"] == 0

    def test_income_expenses_json(self, signed_in, category, txn):
        txn("100.00", category("Pay"))
        txn("-30.00", category("Dining"))
        data = signed_in.get(reverse("chart_income_expenses"), {"month": "2026-10"}).json()
        assert data["income"][-1] == "100.00"
        assert data["expenses"][-1] == "30.00"
        assert data["net"][-1] == "70.00"
        assert len(data["months"]) == len(data["income"]) == 12

    @pytest.mark.parametrize("name", API)
    def test_defaults_to_this_month(self, signed_in, name):
        response = signed_in.get(reverse(name))
        assert response.status_code == 200
        assert response["Content-Type"] == "application/json"

    @pytest.mark.parametrize("name", API)
    def test_bad_month_is_a_400(self, signed_in, name):
        response = signed_in.get(reverse(name), {"month": "2026-13"})
        assert response.status_code == 400
        assert response.json() == {"month": "Use YYYY-MM."}

    @pytest.mark.parametrize("name", API)
    def test_only_your_numbers(self, signed_in, bobs_spending, name):
        body = signed_in.get(reverse(name), {"month": "2026-10"}).content.decode()
        assert "777" not in body and "8888" not in body

    @pytest.mark.parametrize("name", API)
    def test_anonymous_is_refused(self, client, name):
        response = client.get(reverse(name))
        assert response.status_code in (302, 403)
        assert "slices" not in response.content.decode()

    @pytest.mark.parametrize("name", API)
    def test_read_only(self, signed_in, name):
        assert signed_in.post(reverse(name), {}, content_type="application/json").status_code in (
            403,
            405,
        )

    def test_no_browsable_api(self, signed_in):
        response = signed_in.get(reverse("chart_income_expenses"), HTTP_ACCEPT="text/html")
        assert response["Content-Type"] == "application/json"
