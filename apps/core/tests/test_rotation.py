from io import StringIO

import pytest
from allauth.mfa.models import Authenticator
from cryptography.fernet import Fernet
from django.core.management import CommandError, call_command
from django.db import connection

from apps.core import crypto
from tests.testapp.models import Note

OLD, NEW = Fernet.generate_key().decode(), Fernet.generate_key().decode()


def raw_body(note):
    with connection.cursor() as cursor:
        cursor.execute("SELECT body FROM testapp_note WHERE id = %s", [note.pk.hex])
        return cursor.fetchone()[0]


def rotate(*args):
    out = StringIO()
    call_command("rotate_encryption_keys", *args, stdout=out)
    return out.getvalue()


@pytest.fixture
def old_data(settings, alice):
    settings.FIELD_ENCRYPTION_KEY = OLD
    notes = [Note.objects.create(user=alice, title=str(i), body=f"body {i}") for i in range(5)]
    Note.objects.create(user=alice, title="no secret", body="b", secret=None)
    totp = Authenticator.objects.create(
        user=alice, type="totp", data={"secret": crypto.encrypt("TOTPSECRET")}
    )
    codes = Authenticator.objects.create(
        user=alice,
        type="recovery_codes",
        data={
            "seed": crypto.encrypt("seed"),
            "used_mask": 0,
            "migrated_codes": [crypto.encrypt("111"), crypto.encrypt("222")],
        },
    )
    settings.FIELD_ENCRYPTION_KEY = f"{NEW},{OLD}"
    return notes, totp, codes


def test_rotation_reencrypts_fields_and_mfa_data_under_the_first_key(settings, old_data):
    notes, totp, codes = old_data
    out = rotate("--batch-size", "2")
    assert "testapp.Note: 6 row(s) re-encrypted" in out
    assert "mfa.Authenticator: 2 row(s) re-encrypted" in out

    settings.FIELD_ENCRYPTION_KEY = NEW  # the old key is gone
    assert [Note.objects.get(pk=n.pk).body for n in notes] == [f"body {i}" for i in range(5)]
    assert Note.objects.get(title="no secret").secret is None
    totp.refresh_from_db()
    codes.refresh_from_db()
    assert crypto.decrypt(totp.data["secret"]) == "TOTPSECRET"
    assert crypto.decrypt(codes.data["seed"]) == "seed"
    assert [crypto.decrypt(c) for c in codes.data["migrated_codes"]] == ["111", "222"]
    assert codes.data["used_mask"] == 0


def test_rotation_leaves_timestamps_alone(old_data):
    notes, _, _ = old_data
    before = Note.objects.get(pk=notes[0].pk).updated_at
    rotate()
    assert Note.objects.get(pk=notes[0].pk).updated_at == before


def test_dry_run_writes_nothing(old_data):
    notes, totp, _ = old_data
    token = raw_body(notes[0])
    out = rotate("--dry-run")
    assert "testapp.Note: 6 row(s) would be re-encrypted" in out
    assert raw_body(notes[0]) == token
    totp.refresh_from_db()
    assert totp.data["secret"] == old_data[1].data["secret"]


def test_undecryptable_values_stop_the_model_without_printing_them(settings, old_data):
    notes, _, _ = old_data
    token = raw_body(notes[0])
    settings.FIELD_ENCRYPTION_KEY = NEW  # old key missing: nothing decrypts
    with pytest.raises(CommandError) as error:
        rotate()
    assert "testapp.Note: 6 value(s) don't decrypt" in str(error.value)
    assert token not in str(error.value)
    assert raw_body(notes[0]) == token
