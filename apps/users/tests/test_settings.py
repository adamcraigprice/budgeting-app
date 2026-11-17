import pytest
from django.urls import reverse

from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.users import services
from apps.users.models import UserSettings

pytestmark = pytest.mark.django_db


def test_defaults_without_a_row(alice):
    settings = services.settings_for(alice)
    assert not UserSettings.objects.filter(user=alice).exists()
    assert settings.term_mode is False
    assert services.term_mode_on(alice) is False


def test_set_term_mode_creates_then_updates_and_audits(alice):
    actor = Actor.for_user(alice)
    services.set_term_mode(actor, True)
    assert services.term_mode_on(alice) is True
    services.set_term_mode(actor, False)
    assert UserSettings.objects.filter(user=alice).count() == 1
    assert services.term_mode_on(alice) is False
    events = AuditEvent.objects.filter(user=alice, object_type="users.usersettings")
    assert [e.action for e in events.order_by("created_at")] == ["create", "update"]


def test_cannot_set_another_users_term_mode(alice, bob):
    from django.core.exceptions import PermissionDenied

    with pytest.raises(PermissionDenied):
        services.set_term_mode(Actor.for_user(bob), True, user=alice)
    assert services.term_mode_on(alice) is False


def test_one_row_per_user(alice):
    from django.db import IntegrityError

    UserSettings.objects.create(user=alice)
    with pytest.raises(IntegrityError):
        UserSettings.objects.create(user=alice)


def test_settings_page_and_toggle(client, alice, bob):
    services.set_term_mode(Actor.for_user(bob), True)
    client.force_login(alice)
    page = client.get(reverse("settings")).content.decode()
    assert 'Term mode</span> <span class="badge">Off</span>' in page and "Turn term mode on" in page
    response = client.post(reverse("term_mode_toggle"), {"term_mode": "on"})
    assert response.status_code == 302 and response.url == reverse("terms")
    assert services.term_mode_on(alice)
    page = client.get(reverse("settings")).content.decode()
    assert (
        'Term mode</span> <span class="badge success">On</span>' in page
        and "Turn term mode off" in page
    )
    response = client.post(reverse("term_mode_toggle"), {"term_mode": "off"}, follow=True)
    assert "Your terms are kept" in response.content.decode()
    assert not services.term_mode_on(alice)
    assert services.term_mode_on(bob)


def test_toggle_is_post_only(client, alice):
    client.force_login(alice)
    assert client.get(reverse("term_mode_toggle")).status_code == 405
