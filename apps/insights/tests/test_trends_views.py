from datetime import date

import pytest
from django.urls import reverse

from apps.banking.models import Account
from apps.transactions.models import Category

pytestmark = pytest.mark.django_db

API = [
    "chart_month_over_month",
    "chart_week_over_week",
    "chart_savings_rate",
    "chart_top_merchants",
    "chart_projection",
]


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


@pytest.fixture
def bobs_spending(bob, txn):
    account = Account.objects.create(user=bob, name="Bob's", type="chequing")
    txn("-777.00", Category.objects.get(user=bob, name="Dining"), account=account, user=bob)
    txn("8888.00", Category.objects.get(user=bob, name="Pay"), account=account, user=bob)


class TestTrendsPage:
    def test_tables_charts_and_calendar(self, signed_in, category, txn, older):
        txn("-30.00", category("Dining"))
        txn("-20.00", category("Dining"), day=date(2026, 9, 10))
        txn("2000.00", category("Pay"))
        response = signed_in.get(reverse("trends"), {"month": "2026-10"})
        assert response.status_code == 200
        html = response.content.decode()
        assert "Spent $30.00 in October 2026, up $10.00 (50.0%) on September 2026." in html
        assert "98.5%" in html  # savings rate
        assert '<a href="/transactions/?q=%22Shop%22' in html
        assert 'class="heatmap"' in html and "heat-4" in html
        # The biggest day is the darkest square in light and the lightest in dark.
        assert "The stronger the colour, the more you spent" in html
        assert f'data-url="{reverse("chart_projection")}?month=2026-10"' in html
        for name in API:
            assert reverse(name) in html
        assert "?month=2026-09" in html and "?month=2026-11" in html

    def test_no_comparison_with_a_month_the_transactions_dont_cover(self, signed_in, category, txn):
        txn("-30.00", category("Dining"))
        txn("-20.00", category("Dining"), day=date(2026, 9, 28))
        html = signed_in.get(reverse("trends"), {"month": "2026-10"}).content.decode()
        assert (
            "Spent $30.00 in October 2026. Your transactions start on Sep 28, 2026, so "
            "there's no full September to compare it with." in html
        )
        assert "(50.0%)" not in html

    def test_no_transactions_at_all_is_one_empty_state(self, signed_in, bobs_spending):
        html = signed_in.get(reverse("trends")).content.decode()
        assert html.count('class="empty"') == 1 and reverse("import_upload") in html
        assert "At this pace" not in html and "No-spend days" not in html
        assert "<canvas" not in html

    def test_empty_month(self, signed_in, category, txn):
        txn("-30.00", category("Dining"), day=date(2025, 3, 2))
        html = signed_in.get(reverse("trends"), {"month": "2026-10"}).content.decode()
        assert "No spending in September 2026 or October 2026." in html
        assert "so there's no savings rate" in html
        assert "No spending in the 12 weeks to Nov 1, 2026." in html

    def test_no_savings_rate_from_the_end_of_a_month(self, signed_in, category, txn):
        txn("2.67", category("Pay"), day=date(2026, 9, 28))
        txn("-25.04", category("Dining"), day=date(2026, 9, 29))
        html = signed_in.get(reverse("trends"), {"month": "2026-10"}).content.decode()
        assert "837" not in html
        assert (
            "Your transactions start on Sep 28, 2026, partway through September 2026. A savings "
            "rate needs a month with income from its start." in html
        )

    def test_a_bad_month_falls_back_to_this_month(self, signed_in, category, txn):
        txn("-30.00", category("Dining"), day=date(2025, 3, 2))
        response = signed_in.get(reverse("trends"), {"month": "nope"})
        assert response.status_code == 200 and response.context["is_this_month"]
        assert "Back to this month" not in response.content.decode()

    def test_only_your_numbers(self, signed_in, bobs_spending, category, txn):
        txn("-30.00", category("Dining"), day=date(2025, 3, 2))
        html = signed_in.get(reverse("trends"), {"month": "2026-10"}).content.decode()
        assert "777" not in html and "8,888" not in html

    def test_in_spendings_tab_row(self, signed_in):
        html = signed_in.get(reverse("transaction_list")).content.decode()
        tabs = html.split('<nav class="section-tabs"', 1)[1].split("</nav>", 1)[0]
        assert f'href="{reverse("trends")}"' in tabs

    def test_anonymous_is_sent_to_sign_in(self, client):
        response = client.get(reverse("trends"))
        assert response.status_code == 302


class TestApi:
    def test_month_over_month(self, signed_in, category, txn):
        txn("-30.00", category("Dining"))
        txn("-20.00", category("Dining"), day=date(2026, 9, 10))
        data = signed_in.get(reverse("chart_month_over_month"), {"month": "2026-10"}).json()
        assert data == {
            "month": "2026-10",
            "label": "October 2026",
            "previous_label": "September 2026",
            "rows": [
                {
                    "name": "Dining",
                    "color": "orange",
                    "this_month": "30.00",
                    "last_month": "20.00",
                    "change": "10.00",
                }
            ],
            "unconverted": 0,
        }

    def test_week_over_week(self, signed_in, category, txn):
        txn("-30.00", category("Dining"), day=date(2026, 9, 30))
        data = signed_in.get(reverse("chart_week_over_week"), {"month": "2026-09"}).json()
        assert data["weeks"][-1] == "2026-09-28"
        assert data["labels"][-1] == "Sep 28"
        assert data["amounts"][-1] == "30.00" and len(data["amounts"]) == 12
        assert data["average"] == "30.00" and data["partial"] is False

    def test_savings_rate(self, signed_in, category, txn, older):
        txn("-500.00", category("Rent"))
        txn("2000.00", category("Pay"))
        data = signed_in.get(reverse("chart_savings_rate"), {"month": "2026-10"}).json()
        assert data["rates"][-2:] == [None, "75.0"]
        assert data["income"][-1] == "2000.00" and data["saved"][-1] == "1500.00"
        assert data["months"][-1] == "2026-10"

    def test_top_merchants(self, signed_in, category, txn):
        txn("-30.00", category("Dining"))
        data = signed_in.get(reverse("chart_top_merchants"), {"month": "2026-10"}).json()
        assert data["total"] == "30.00"
        assert data["merchants"] == [
            {
                "name": "Shop",
                "amount": "30.00",
                "purchases": 1,
                "share": "100.0",
                "url": "/transactions/?q=%22Shop%22&kind=expense&start=2026-10-01&end=2026-10-31",
            }
        ]

    def test_projection_of_a_past_month(self, signed_in, category, txn):
        txn("-30.00", category("Dining"), day=date(2025, 3, 2))
        data = signed_in.get(reverse("chart_projection"), {"month": "2025-03"}).json()
        assert data["is_current"] is False
        assert data["actual"][:2] == ["0.00", "30.00"] and data["actual"][-1] == "30.00"
        assert data["projected"] == [None] * 31
        assert data["total"] == "30.00" and data["planned"] is None
        assert data["labels"][:2] == ["1", "2"]

    @pytest.mark.parametrize("name", API)
    def test_only_your_numbers(self, signed_in, bobs_spending, name):
        body = signed_in.get(reverse(name), {"month": "2026-10"}).content.decode()
        assert "777" not in body and "8888" not in body

    @pytest.mark.parametrize("name", API)
    def test_bad_month(self, signed_in, name):
        response = signed_in.get(reverse(name), {"month": "2026-13"})
        assert response.status_code == 400

    @pytest.mark.parametrize("name", API)
    def test_anonymous_refused(self, client, name):
        assert client.get(reverse(name)).status_code in (302, 401, 403)

    @pytest.mark.parametrize("name", API)
    def test_get_only(self, signed_in, name):
        assert signed_in.post(reverse(name)).status_code in (403, 405)


class TestMovedCharts:
    """Spending over time and income vs expenses, which used to be on the dashboard."""

    def test_both_charts_and_their_tables(self, signed_in, category, txn):
        txn("-30.00", category("Dining"))
        txn("2000.00", category("Pay"))
        html = signed_in.get(reverse("trends"), {"month": "2026-10"}).content.decode()
        assert 'x-data="spendingOverTime"' in html and 'x-data="incomeExpenses"' in html
        assert f'data-url="{reverse("chart_spending_over_time")}?month=2026-10"' in html
        assert f'data-url="{reverse("chart_income_expenses")}?month=2026-10"' in html
        assert "Monthly spending by category, November 2025 to October 2026" in html
        assert '<th class="num">Dining</th>' in html  # spending over time, as a table
        assert '<td class="num">$2,000.00</td>' in html  # income, as a table
        assert '<td class="num">$1,970.00</td>' in html  # net

    def test_net_below_zero_shows_a_minus(self, signed_in, category, txn):
        txn("-80.00", category("Dining"))
        html = signed_in.get(reverse("trends"), {"month": "2026-10"}).content.decode()
        assert '<td class="num">−$80.00</td>' in html

    def test_empty_states(self, signed_in, category, txn):
        txn("-30.00", category("Dining"), day=date(2025, 3, 2))
        html = signed_in.get(reverse("trends"), {"month": "2026-10"}).content.decode()
        assert "No spending in the 12 months to October 2026." in html
        assert "No income or spending in the 12 months to October 2026." in html
        assert 'aria-label="Chart style"' not in html

    def test_only_your_numbers(self, signed_in, bob, category, txn):
        account = Account.objects.create(user=bob, name="Bob's", type="chequing")
        txn("8888.00", Category.objects.get(user=bob, name="Pay"), account=account, user=bob)
        txn("-30.00", category("Dining"))
        html = signed_in.get(reverse("trends"), {"month": "2026-10"}).content.decode()
        assert "$8,888" not in html
