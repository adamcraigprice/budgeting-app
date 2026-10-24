"""Symmetric encryption for data at rest, keyed by FIELD_ENCRYPTION_KEY.

The setting is a comma-separated list of Fernet keys: the first encrypts, every key can decrypt,
so a new key can be put first and old data re-encrypted later (`rotate_encryption_keys`). The
encrypted model field (apps/core/fields.py) builds on these helpers.

Blind indexes are HMAC-SHA256 under BLIND_INDEX_KEY, a separate key that is never rotated: they
allow equality lookups and dedupe on values that are only stored encrypted (or not at all).
"""

import hashlib
import hmac
from functools import cache

from cryptography.fernet import Fernet, MultiFernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


@cache
def _fernet(keys):
    keys = [key.strip() for key in keys.split(",") if key.strip()]
    if not keys:
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEY is not set.")
    return MultiFernet([Fernet(key) for key in keys])


def encrypt(text: str) -> str:
    return _fernet(settings.FIELD_ENCRYPTION_KEY).encrypt(text.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet(settings.FIELD_ENCRYPTION_KEY).decrypt(token.encode()).decode()


def rotate(token: str) -> str:
    """Re-encrypts a token made with any configured key under the first key."""
    return _fernet(settings.FIELD_ENCRYPTION_KEY).rotate(token.encode()).decode()


def blind_index(value: str, purpose: str) -> str:
    """HMAC of `value`, normalised by the caller. `purpose` names the field, so equal values in
    different fields give unrelated hashes."""
    key = settings.BLIND_INDEX_KEY
    if len(key) < 32:
        raise ImproperlyConfigured("BLIND_INDEX_KEY must be at least 32 characters.")
    message = f"{purpose}\x00{value}".encode()
    return hmac.new(key.encode(), message, hashlib.sha256).hexdigest()
