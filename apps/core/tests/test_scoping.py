from decimal import Decimal

import pytest
from django.contrib.auth.models import AnonymousUser
from django.urls import reverse

from apps.core.models import AuditEvent
from tests.testapp.forms import NoteForm
from tests.testapp.models import Folder, Note

pytestmark = pytest.mark.urls("tests.testapp.urls")


def test_for_user_returns_only_the_owners_rows(alice, bob):
    mine = Note.objects.create(user=alice, title="mine")
    Note.objects.create(user=bob, title="theirs")
    assert list(Note.objects.for_user(alice)) == [mine]
    assert list(Note.objects.for_user(AnonymousUser())) == []
    assert list(Note.objects.for_user(None)) == []


def test_mixin_returns_404_for_another_users_object(client, alice, bob):
    note = Note.objects.create(user=alice, title="mine")
    client.force_login(alice)
    assert client.get(reverse("note_detail", args=[note.pk])).status_code == 200
    client.force_login(bob)
    assert client.get(reverse("note_detail", args=[note.pk])).status_code == 404


def test_form_offers_only_the_users_own_related_rows(alice, bob):
    mine = Folder.objects.create(user=alice, name="mine")
    theirs = Folder.objects.create(user=bob, name="theirs")
    form = NoteForm(user=alice)
    assert list(form.fields["folder"].queryset) == [mine]
    posted = NoteForm({"title": "t", "amount": "1", "folder": theirs.pk}, user=alice)
    assert not posted.is_valid()
    assert "folder" in posted.errors


def test_update_view_saves_through_services_and_audits(client, alice):
    folder = Folder.objects.create(user=alice, name="f")
    note = Note.objects.create(user=alice, title="old", amount=Decimal("1.00"), body="secret")
    client.force_login(alice)
    response = client.post(
        reverse("note_update", args=[note.pk]),
        {"title": "new", "amount": "2.50", "folder": folder.pk, "body": "new secret"},
    )
    assert response.status_code == 302
    note.refresh_from_db()
    assert (note.title, note.amount, note.body) == ("new", Decimal("2.50"), "new secret")
    event = AuditEvent.objects.get(action="update")
    # The form had already changed the instance; the diff still comes from the stored row.
    assert event.changes == {
        "title": {"old": "old", "new": "new"},
        "amount": {"old": "1.00", "new": "2.50"},
        "folder": {"old": None, "new": str(folder.pk)},
        "body": {"changed": True},
    }
