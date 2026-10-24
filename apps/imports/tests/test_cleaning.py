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
        ("[DN]PIZZA NOVA #123", "-45.67", "Pizza Nova"),
        ("PIZZA NOVA # 123 TORONTO ON", "-45.67", "Pizza Nova"),
        ("[PR]BILL PAYMENT ROGERS, ACCT 123456789", "-89.99", "Bill Payment Rogers, Acct"),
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
    assert clean_merchant("ETRANSIT PASS", Decimal("-5")) == "Etransit Pass"


def test_clean_merchant_fits_the_field():
    assert len(clean_merchant("A" * 300, Decimal("-1"))) == 100


@pytest.mark.parametrize(
    ("description", "amount", "expected"),
    [
        ("Point of Sale - Interac RETAIL PURCHASE 000001234567 PIZZA NOVA", "-45.67", "Pizza Nova"),
        ("Electronic Funds Transfer PAY ACME CORP", "2345.10", "Acme Corp"),
        ("Internet Banking INTERNET BILL PAY 000000123456 ROGERS", "-89.99", "Rogers"),
        ("Internet Banking E-TRANSFER 010123456789 Jane Example", "-1500", "E-transfer (sent)"),
        ("Interac e-Transfer to Jane Example", "-1500", "E-transfer (sent)"),
        ("Received from John Sample", "25", "Transfer (received)"),
        ("Sent to John Sample", "-25", "Transfer (sent)"),
        ("Direct deposit from ACME CORP", "2345.10", "Direct deposit from ACME CORP"),
    ],
)
def test_clean_merchant_cibc_and_wealthsimple(description, amount, expected):
    assert clean_merchant(description, Decimal(amount)) == expected


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("[DN]LOBLAWS 1234 TORONTO ON", "Loblaws"),
        ("BEST BUY #987 TORONTO, ON", "Best Buy"),
        ("TIM HORTONS #1234 NORTH YORK ON", "Tim Hortons"),
        ("PIZZA NOVA #123 TORONTO ON (REFUND)", "Pizza Nova"),
        ("SQ *BLUE BOTTLE COFFEE", "Blue Bottle Coffee"),
        ("TST-PIZZA NOVA", "Pizza Nova"),
        ("PAYPAL *STEAM GAMES", "Steam Games"),
        ("MCDONALD'S #40 MISSISSAUGA ON", "Mcdonald's"),
        ("ATM WITHDRAWAL", "ATM Withdrawal"),
        ("LONDON DRUGS", "London Drugs"),
        ("Pizza Nova Toronto", "Pizza Nova"),
        ("Direct deposit from ACME CORP", "Direct deposit from ACME CORP"),
    ],
)
def test_basic_merchant_normalization(description, expected):
    assert clean_merchant(description, Decimal("-1")) == expected


@pytest.mark.parametrize("description", ["TORONTO ON", "ON", "1234"])
def test_normalization_keeps_at_least_one_word(description):
    assert clean_merchant(description, Decimal("-1")) not in ("", "Unknown")
