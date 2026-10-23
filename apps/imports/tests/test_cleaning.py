from decimal import Decimal

import pytest

from apps.core.validators import ACCOUNT_NUMBER_SHAPE
from apps.imports.cleaning import clean_merchant, strip_identifiers


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("BILL PAYMENT ROGERS ACCT 123456789", "BILL PAYMENT ROGERS ACCT"),
        ("CARD 5191 0000 1111 2222 PURCHASE", "CARD PURCHASE"),
        ("CARD 5191-0000-1111-2222", "CARD"),
        ("TRANSIT 00012 INST 001", "TRANSIT INST 001"),
        ("LOBLAWS 1234 TORONTO", "LOBLAWS 1234 TORONTO"),
        ("REF 1234 5678 9012", "REF"),
    ],
)
def test_strip_identifiers(text, expected):
    assert strip_identifiers(text) == expected


def test_stripped_text_never_matches_the_account_number_shape():
    for text in ["1234 5678 99999 9012", "12345678901234567890", "0000-1111-2222-3333-4444"]:
        assert not ACCOUNT_NUMBER_SHAPE.search(strip_identifiers(text))


@pytest.mark.parametrize(
    ("description", "amount", "expected"),
    [
        ("[DN]PIZZA NOVA #123", "-45.67", "PIZZA NOVA"),
        ("PIZZA NOVA # 123 TORONTO ON", "-45.67", "PIZZA NOVA TORONTO ON"),
        ("[PR]BILL PAYMENT ROGERS, ACCT 123456789", "-89.99", "BILL PAYMENT ROGERS, ACCT"),
        ("[CW] INTERAC E-TRANSFER SENT JANE EXAMPLE", "-1500", "E-transfer (sent)"),
        ("[DS]INTERAC ETRNSFR RECEIVED JOHN SAMPLE", "250", "E-transfer (received)"),
        ("E TRANSFER AUTODEPOSIT J SAMPLE", "250", "E-transfer (received)"),
        ("INTERAC E-TFR JANE", "-10", "E-transfer (sent)"),
        ("[DN] #12345", "-1", "Unknown"),
        ("", "-1", "Unknown"),
    ],
)
def test_clean_merchant(description, amount, expected):
    assert clean_merchant(description, Decimal(amount)) == expected


def test_words_that_merely_start_with_e_arent_e_transfers():
    assert clean_merchant("ETRANSIT PASS", Decimal("-5")) == "ETRANSIT PASS"


def test_clean_merchant_fits_the_field():
    assert len(clean_merchant("A" * 300, Decimal("-1"))) == 100
