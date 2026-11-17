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
    def test_tables_charts_and_calendar(self, signed_in, category, txn):
        txn("-30.00", category("Dining"))
        txn("-20.00", category("Dining"), day=date(2026, 9, 10))
        txn("2000.00", category("Pay"))
        response = signed_in.get(reverse("trends"), {"month": "2026-10"})
        assert response.status_code == 200
        html = response.content.decode()
        assert "Spent $30.00 in October 2026, up $10.00 (50.0%) on September 2026." in html
        assert "98.5%" in html  # savings rate
        assert '<a href="/transactions/?q=Shop' in html
        assert 'class="heatmap"' in html and "heat-4" in html
        assert f'data-url="{reverse("chart_projection")}?month=2026-10"' in html
        for name in API:
            assert reverse(name) in html
        assert "?month=2026-09" in html and "?month=2026-11" in html

    def test_empty_month(self, signed_in):
        html = signed_in.get(reverse("trends"), {"month": "2026-10"}).content.decode()
        assert "No spending in September 2026 or October 2026." in html
        assert "so there's no savings rate" in html

    def test_a_bad_month_falls_back_to_this_month(self, signed_in):
        response = signed_in.get(reverse("trends"), {"month": "nope"})
        assert response.status_code == 200 and response.context["is_this_month"]
        assert "Back to this month" not in response.content.decode()

    def test_only_your_numbers(self, signed_in, bobs_spending):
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
        assert data["labels"][-1] == "28 Sep"
        assert data["amounts"][-1] == "30.00" and len(data["amounts"]) == 12
        assert data["average"] == "2.50" and data["partial"] is False

    def test_savings_rate(self, signed_in, category, txn):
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
                "url": "/transactions/?q=Shop&kind=expense&start=2026-10-01&end=2026-10-31",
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


class TestDashboardProjection:
    def test_card_this_month_only(self, signed_in, category, txn):
        from django.utils import timezone

        txn("-30.00", category("Dining"), day=timezone.localdate())
        html = signed_in.get(reverse("home")).content.decode()
        assert "Month-end projection" in html and "See trends" in html
        html = signed_in.get(reverse("home"), {"month": "2025-01"}).content.decode()
        assert "Month-end projection" not in html

    def test_no_card_without_spending(self, signed_in):
        assert "Month-end projection" not in signed_in.get(reverse("home")).content.decode()
