import pytest
from cryptography.fernet import Fernet, InvalidToken
from django.core.exceptions import ImproperlyConfigured

from apps.core import crypto


def test_round_trip_and_ciphertext_hides_the_text():
    token = crypto.encrypt("secret value")
    assert "secret value" not in token
    assert crypto.decrypt(token) == "secret value"


def test_old_keys_still_decrypt_after_rotation(settings):
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    settings.FIELD_ENCRYPTION_KEY = old
    token = crypto.encrypt("rotated")

    settings.FIELD_ENCRYPTION_KEY = f"{new},{old}"
    assert crypto.decrypt(token) == "rotated"
    # New data is encrypted with the first key only.
    settings.FIELD_ENCRYPTION_KEY = new
    assert crypto.decrypt(crypto.encrypt("fresh")) == "fresh"
    with pytest.raises(InvalidToken):
        crypto.decrypt(token)


def test_missing_key_is_a_configuration_error(settings):
    settings.FIELD_ENCRYPTION_KEY = " , "
    with pytest.raises(ImproperlyConfigured):
        crypto.encrypt("x")
