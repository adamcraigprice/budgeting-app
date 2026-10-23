"""Model fields for sensitive data: encrypted text and its blind index."""

from django.db import models
from django.db.models.lookups import IsNull

from . import crypto


class EncryptedTextField(models.TextField):
    """Stores a Fernet token (apps/core/crypto.py); Python code only ever sees the plaintext.

    Tokens are randomised, so the database can't compare them: every lookup except `isnull`
    raises FieldError. Filter and dedupe on a BlindIndexField instead.
    """

    description = "Text encrypted with FIELD_ENCRYPTION_KEY"

    def get_lookup(self, lookup_name):
        return IsNull if lookup_name == "isnull" else None

    def get_transform(self, lookup_name):
        return None

    def from_db_value(self, value, expression, connection):
        return None if value is None else crypto.decrypt(value)

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        return None if value is None else crypto.encrypt(value)


class BlindIndexField(models.CharField):
    """Hex HMAC-SHA256 from `crypto.blind_index`, set by services from the plaintext."""

    description = "Blind index (HMAC-SHA256) of a sensitive value"

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("max_length", 64)
        kwargs.setdefault("db_index", True)
        kwargs.setdefault("editable", False)
        super().__init__(*args, **kwargs)
