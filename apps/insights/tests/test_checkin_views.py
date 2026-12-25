from datetime import date

import pytest
from django.urls import reverse

from apps.core.models import AuditEvent
from apps.insights.models import CheckIn

from .test_card_views import checkin_for

pytestmark = pytest.mark.django_db


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


def test_opening_marks_it_read(signed_in, alice):
    checkin = checkin_for(alice, date(2026, 10, 19))
    page = signed_in.get(checkin.get_absolute_url())
    assert page.status_code == 200
    html = page.content.decode()
    assert "<strong>Quiet week.</strong>" in html and "<li>Nothing much</li>" in html
    checkin.refresh_from_db()
    assert checkin.read_at is not None


def test_the_text_is_escaped(signed_in, alice):
    checkin = checkin_for(alice, date(2026, 10, 19))
    checkin.text = "<script>alert(1)</script>"
    checkin.save()
    html = signed_in.get(checkin.get_absolute_url()).content.decode()
    assert "<script>alert(1)" not in html and "&lt;script&gt;" in html


def test_dismiss_from_the_dashboard(signed_in, alice):
    checkin = checkin_for(alice, date(2026, 10, 19))
    url = reverse("checkin_read", kwargs={"pk": checkin.pk})
    assert signed_in.get(url).status_code == 200  # a confirm page
    response = signed_in.post(url, HTTP_HX_REQUEST="true")
    assert response.status_code == 200 and response.content == b""
    checkin.refresh_from_db()
    assert checkin.read_at is not None
    assert "Your weekly check-in is ready" not in signed_in.get("/").content.decode()


def test_delete(signed_in, alice):
    checkin = checkin_for(alice, date(2026, 10, 19))
    url = reverse("checkin_delete", kwargs={"pk": checkin.pk})
    assert signed_in.get(url).status_code == 200
    response = signed_in.post(url)
    assert response.status_code == 302 and response.url == reverse("insights")
    assert not CheckIn.objects.exists()
    assert AuditEvent.objects.filter(action="delete", object_type="insights.checkin").exists()


def test_another_user_cannot_delete(client, alice, bob):
    checkin = checkin_for(alice, date(2026, 10, 19))
    client.force_login(bob)
    url = reverse("checkin_delete", kwargs={"pk": checkin.pk})
    assert client.post(url).status_code == 404
    assert CheckIn.objects.filter(pk=checkin.pk).exists()


def summary_for(user, start, read=False):
    checkin = checkin_for(user, start, read)
    checkin.kind = "monthly"
    checkin.period_end = date(start.year, start.month, 31)
    checkin.numbers = (
        '{"month": {"start": "2026-10-01", "end": "2026-10-31", "name": "October 2026"}, '
        '"spent": "342.00", "last_month": {"name": "September", "spent": "300.00", '
        '"change": "42.00", "direction": "up"}, "months_averaged": 0, '
        '"income": {"income": "0.00", "saved": "-342.00", "rate_percent": null, '
        '"last_month_rate_percent": null}, "net_worth": null, "categories_up": [], '
        '"categories_down": [], "budgets": {"rows": [], "over": 0, "under": 0}, '
        '"no_spend_days": 29, "days_counted": 31, "goals": {"active": 0, "behind": []}, '
        '"recurring": {"new": [], "price_increases": []}, "room": [], "next_month": null, '
        '"unconverted": 0}'
    )
    checkin.save()
    return checkin


def test_a_summary_page(signed_in, alice):
    summary = summary_for(alice, date(2026, 10, 1))
    html = signed_in.get(summary.get_absolute_url()).content.decode()
    assert "October 2026 summary" in html and "Monthly summary, written" in html
    assert "Spent in October 2026" in html and "29 of 31" in html


def test_the_insights_page_lists_summaries_apart(signed_in, alice):
    summary_for(alice, date(2026, 10, 1))
    checkin_for(alice, date(2026, 10, 19))
    html = signed_in.get(reverse("insights")).content.decode()
    summaries_at, checkins_at = html.index("Monthly summaries"), html.index("Weekly check-ins")
    assert summaries_at < html.index("October 2026 summary") < checkins_at
    assert html.index("Week of Oct 19 – 25, 2026") > checkins_at


def test_the_dashboard_shows_the_summary_first(signed_in, alice):
    checkin_for(alice, date(2026, 10, 26))
    summary_for(alice, date(2026, 10, 1))
    html = signed_in.get("/").content.decode()
    assert "Your October 2026 summary is ready" in html
    assert "Your weekly check-in is ready" not in html


def test_delete_a_summary(signed_in, alice):
    summary = summary_for(alice, date(2026, 10, 1))
    url = reverse("checkin_delete", kwargs={"pk": summary.pk})
    assert "A deleted month isn" in signed_in.get(url).content.decode()
    response = signed_in.post(url, follow=True)
    assert "Deleted the summary." in response.content.decode()
