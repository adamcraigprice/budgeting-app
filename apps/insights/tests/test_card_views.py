from datetime import date

import pytest
from django.urls import reverse

from apps.banking.models import Account
from apps.budgets.models import Budget
from apps.insights import cards
from apps.insights.models import CheckIn, InsightCard
from apps.transactions.models import Category

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 28)


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args, **kwargs: TODAY)


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


def over_budget(user, txn, amount="-280.00", account=None):
    dining = Category.objects.get(user=user, name="Dining")
    Budget.objects.create(
        user=user, category=dining, period="monthly", amount="250.00", start_date=date(2026, 1, 1)
    )
    kwargs = {"account": account, "user": user} if account else {}
    txn(amount, dining, date(2026, 10, 2), **kwargs)


def checkin_for(user, start, read=False):
    from django.utils import timezone

    return CheckIn.objects.create(
        user=user,
        kind="weekly",
        period_start=start,
        period_end=date.fromordinal(start.toordinal() + 6),
        numbers='{"spent": "1.00", "weeks_averaged": 0, "top_categories": [], '
        '"budgets": {"rows": [], "over": 0, "under": 0}, "no_spend_days": 7, '
        '"goals": {"active": 0}, "projection": null, "cards": []}',
        text="**Quiet week.**\n\n- Nothing much",
        written_by="template",
        read_at=timezone.now() if read else None,
    )


class TestInsightsPage:
    def test_lists_cards_and_checkins_newest_first(self, signed_in, alice, txn):
        over_budget(alice, txn)
        checkin_for(alice, date(2026, 10, 12), read=True)
        checkin_for(alice, date(2026, 10, 19))
        page = signed_in.get(reverse("insights"))
        assert page.status_code == 200
        html = page.content.decode()
        assert "Dining is over budget" in html
        assert html.index("Week of Oct 19 – 25, 2026") < html.index("Week of Oct 12 – 18, 2026")
        assert 'aria-current="page"' in html and ">Insights<" in html

    def test_only_my_own(self, signed_in, bob, txn):
        account = Account.objects.create(user=bob, name="Bob's", type="chequing")
        over_budget(bob, txn, "-999.00", account)
        checkin_for(bob, date(2026, 10, 19))
        html = signed_in.get(reverse("insights")).content.decode()
        assert "Dining is over budget" not in html and "Week of 19" not in html
        assert "Nothing needs your attention" in html

    def test_empty(self, signed_in):
        html = signed_in.get(reverse("insights")).content.decode()
        assert "first check-in arrives" in html


class TestDismiss:
    def card(self, alice):
        return cards.insights_for(alice, TODAY).cards[0]

    def test_dismiss_with_htmx(self, signed_in, alice, txn):
        over_budget(alice, txn)
        card = self.card(alice)
        response = signed_in.post(
            reverse("insight_dismiss"),
            {"kind": card.kind, "key": card.key},
            HTTP_HX_REQUEST="true",
        )
        assert response.status_code == 200 and response.content == b""
        assert InsightCard.objects.filter(user=alice, kind=card.kind, period_key=card.key)
        html = signed_in.get(reverse("insights")).content.decode()
        assert "Dismissed for this period (1)" in html

    def test_dismiss_without_js_goes_back(self, signed_in, alice, txn):
        over_budget(alice, txn)
        card = self.card(alice)
        response = signed_in.post(
            reverse("insight_dismiss"), {"kind": card.kind, "key": card.key, "next": "/"}
        )
        assert response.status_code == 302 and response.url == "/"
        response = signed_in.post(
            reverse("insight_dismiss"),
            {"kind": card.kind, "key": card.key, "next": "https://evil.example/"},
        )
        assert response.url == reverse("insights")

    def test_only_a_card_i_have(self, signed_in, alice, bob, txn):
        account = Account.objects.create(user=bob, name="Bob's", type="chequing")
        over_budget(bob, txn, "-999.00", account)
        bobs = cards.insights_for(bob, TODAY).cards[0]
        response = signed_in.post(reverse("insight_dismiss"), {"kind": bobs.kind, "key": bobs.key})
        assert response.status_code == 404
        assert not InsightCard.objects.exists()
        for data in ({"kind": "nope", "key": "x"}, {"kind": "budget_pace", "key": "made-up"}):
            assert signed_in.post(reverse("insight_dismiss"), data).status_code == 404

    def test_post_only(self, signed_in):
        assert signed_in.get(reverse("insight_dismiss")).status_code == 405


class TestDashboard:
    def test_top_three_and_see_all(self, signed_in, alice, txn, monkeypatch):
        many = [cards.Card("good_news", f"k{n}", cards.GOOD, f"Card {n}", "Text") for n in range(5)]
        monkeypatch.setattr(cards, "every_card", lambda *args, **kwargs: list(many))
        html = signed_in.get(reverse("home")).content.decode()
        assert "Card 2" in html and "Card 3" not in html
        assert "See all 5" in html

    def test_no_cards_no_section(self, signed_in):
        html = signed_in.get(reverse("home")).content.decode()
        assert 'id="insights-heading"' not in html

    def test_the_latest_unread_checkin(self, signed_in, alice):
        older = checkin_for(alice, date(2026, 10, 12))
        latest = checkin_for(alice, date(2026, 10, 19))
        html = signed_in.get(reverse("home")).content.decode()
        assert "Your weekly check-in is ready" in html
        assert latest.get_absolute_url() in html
        latest.read_at = latest.created_at
        latest.save()
        html = signed_in.get(reverse("home")).content.decode()
        # The week before it is history: it waits on the Insights page, not in "Needs you".
        assert older.get_absolute_url() not in html
        assert older.get_absolute_url() in signed_in.get(reverse("insights")).content.decode()
