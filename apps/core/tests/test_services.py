import json
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from apps.core import services
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from tests.testapp.models import Note


def note_events():
    """New users also get audited default categories; these tests look at Note writes only."""
    return AuditEvent.objects.filter(object_type="testapp.note")


def test_create_saves_and_audits_without_sensitive_values(alice):
    note = services.create(
        Actor.for_user(alice), Note, title="t", amount=Decimal("12.34"), body="J. Smith"
    )
    assert note.user == alice
    event = note_events().get()
    assert (event.user, event.actor_type, event.action) == (alice, "user", "create")
    assert (event.object_type, event.object_id) == ("testapp.note", str(note.pk))
    assert event.changes == {
        "title": {"old": None, "new": "t"},
        "amount": {"old": None, "new": "12.34"},
        "body": {"changed": True},
    }
    assert "Smith" not in json.dumps(event.changes)


def test_system_actor_writes_for_a_named_user(alice):
    note = services.create(Actor.system(), Note, user=alice, title="t")
    assert note.user == alice
    assert note_events().get().actor_type == "system"


def test_update_records_only_changes_and_skips_no_ops(alice):
    note = services.create(Actor.for_user(alice), Note, title="t", body="a")
    services.update(Actor.for_user(alice), note, title="t", body="a")
    assert note_events().filter(action="update").count() == 0
    services.update(Actor.for_user(alice), note, body="b")
    event = note_events().get(action="update")
    assert event.changes == {"body": {"changed": True}}
    assert Note.objects.get(pk=note.pk).body == "b"


def test_delete_audits_then_removes(alice):
    note = services.create(Actor.for_user(alice), Note, title="t")
    services.delete(Actor.for_user(alice), note)
    assert not Note.objects.filter(pk=note.pk).exists()
    event = note_events().get(action="delete")
    assert event.object_id == str(note.pk)


def test_a_user_cannot_write_another_users_data(alice, bob):
    note = services.create(Actor.for_user(alice), Note, title="t")
    with pytest.raises(PermissionDenied):
        services.create(Actor.for_user(bob), Note, user=alice, title="x")
    with pytest.raises(PermissionDenied):
        services.update(Actor.for_user(bob), note, title="x")
    # A tampered in-memory owner doesn't help: the stored row decides.
    note.user = bob
    with pytest.raises(PermissionDenied):
        services.delete(Actor.for_user(bob), note)
    assert Note.objects.get(pk=note.pk).title == "t"
    assert note_events().count() == 1


def test_owner_never_changes_and_invalid_data_is_rejected(alice, bob):
    note = services.create(Actor.for_user(alice), Note, title="t")
    with pytest.raises(ValueError):
        services.update(Actor.for_user(alice), note, user=bob)
    with pytest.raises(ValidationError):
        services.update(Actor.for_user(alice), note, title="x" * 51)
    with pytest.raises(ValidationError):
        services.create(Actor.for_user(alice), Note, title="")
    assert note_events().count() == 1


def test_audit_events_are_scoped_like_other_owned_data(alice, bob):
    services.create(Actor.for_user(alice), Note, title="t")
    assert note_events().for_user(bob).count() == 0
    assert note_events().for_user(alice).count() == 1
