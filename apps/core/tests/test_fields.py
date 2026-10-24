import pytest
from django.core.exceptions import FieldError, ImproperlyConfigured
from django.db import connection

from apps.core import crypto
from tests.testapp.models import Note


def stored(note, column):
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {column} FROM testapp_note WHERE id = %s", [note.pk.hex])
        return cursor.fetchone()[0]


def test_encrypted_field_stores_a_token_and_reads_plaintext(alice):
    note = Note.objects.create(user=alice, title="t", body="Rent to J. Smith")
    assert "Smith" not in stored(note, "body")
    assert crypto.decrypt(stored(note, "body")) == "Rent to J. Smith"
    assert Note.objects.get(pk=note.pk).body == "Rent to J. Smith"
    assert Note.objects.values_list("body", flat=True).get() == "Rent to J. Smith"


def test_null_stays_null_and_isnull_works(alice):
    note = Note.objects.create(user=alice, title="t")
    assert stored(note, "secret") is None
    assert Note.objects.get(pk=note.pk).secret is None
    assert Note.objects.filter(secret__isnull=True).count() == 1


@pytest.mark.parametrize("lookup", ["body", "body__exact", "body__icontains", "body__in"])
def test_lookups_on_encrypted_fields_are_refused(alice, lookup):
    value = ["x"] if lookup.endswith("__in") else "x"
    with pytest.raises(FieldError):
        list(Note.objects.filter(**{lookup: value}))


def test_queryset_update_encrypts(alice):
    note = Note.objects.create(user=alice, title="t", body="old")
    Note.objects.filter(pk=note.pk).update(body="new text")
    assert "new text" not in stored(note, "body")
    assert Note.objects.get(pk=note.pk).body == "new text"


def test_blind_index_is_stable_keyed_and_separated_by_purpose(settings):
    a = crypto.blind_index("j smith", "merchant_label")
    assert a == crypto.blind_index("j smith", "merchant_label")
    assert len(a) == 64 and "smith" not in a
    assert a != crypto.blind_index("j smith", "description")
    settings.BLIND_INDEX_KEY = "another-blind-index-key-of-32-chars-or-more"
    assert a != crypto.blind_index("j smith", "merchant_label")


def test_blind_index_finds_rows_by_encrypted_value(alice):
    Note.objects.create(
        user=alice, title="t", body="secret", body_hash=crypto.blind_index("secret", "note_body")
    )
    found = Note.objects.filter(body_hash=crypto.blind_index("secret", "note_body"))
    assert [n.body for n in found] == ["secret"]


def test_short_blind_index_key_is_a_configuration_error(settings):
    settings.BLIND_INDEX_KEY = "too-short"
    with pytest.raises(ImproperlyConfigured):
        crypto.blind_index("x", "p")
