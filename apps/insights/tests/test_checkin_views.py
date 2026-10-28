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
