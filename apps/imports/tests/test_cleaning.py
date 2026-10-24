from decimal import Decimal

import pytest

from apps.ai import scanner
from apps.core.validators import ACCOUNT_NUMBER_SHAPE
from apps.imports.cleaning import clean_merchant, clean_name, counterparty, strip_identifiers


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("BILL PAYMENT ROGERS ACCT 123456789", "BILL PAYMENT ROGERS ACCT"),
        ("CARD 5191 0000 1111 2222 PURCHASE", "CARD PURCHASE"),
        ("CARD 5191-0000-1111-2222", "CARD"),
        ("TRANSIT 00012 INST 001", "TRANSIT INST 001"),
        ("LOBLAWS 1234 TORONTO", "LOBLAWS 1234 TORONTO"),
        ("REF 1234 5678 9012", "REF"),
        ("ENBRIDGE ACCT 12-3456", "ENBRIDGE ACCT"),
        ("CALL 416-555-0199 OR 416 555 0199", "CALL OR"),
        ("GIC 1234567890 2027", "GIC 2027"),
        ("PAID 2026-10-03 STORE 12", "PAID 2026-10-03 STORE 12"),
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
        ("[PR]BILL PAYMENT ROGERS, ACCT 123456789", "-89.99", "Rogers"),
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


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("TST-PIZZA NOVA 1234 TOR", "Pizza Nova"),
        ("SQ *BLUE BOTTLE 0042 VAN", "Blue Bottle"),
        ("[PR]BILL PAYMENT ROGERS, ACCT 123456789", "Rogers"),
        ("BILL PAYMENT ENBRIDGE GAS ACCT # 12-3456", "Enbridge Gas"),
        ("BELL CANADA A/C XXXX1234", "Bell Canada"),
        ("ROGERS ******1234", "Rogers"),
        ("Internet Banking INTERNET BILL PAY 000000123456 ROGERS", "Rogers"),
        ("NETFLIX.COM REF#A1B2C3", "Netflix.com"),
        ("HYDRO ONE CONF: 88A7 TORONTO ON", "Hydro One"),
        ("AMAZON.CA ORDER 702-1234567 (416) 555-0199", "Amazon.ca"),
        ("UBER EATS 1-800-555-0199", "Uber Eats"),
        ("CINEPLEX 12 3456 789", "Cineplex"),
        ("PIZZA NOVA REF", "Pizza Nova"),
        ("MAIL ORDER PHARMACY", "Mail Order Pharmacy"),
        ("ACCOUNT FEE", "Account Fee"),
        ("407 ETR", "407 Etr"),
    ],
)
def test_cleanup_v2(description, expected):
    assert clean_merchant(description, Decimal("-1")) == expected


@pytest.mark.parametrize(
    ("description", "expected"),
    [
        ("UBER CANADA/UBERTRIP TORONTO ON M5V 2T6", "Uber Canada/ubertrip"),
        ("PRESTO AUTOLOAD L4B3K1", "Presto Autoload"),
        ("SAMPLE APPS CO 90210-1234", "Sample Apps Co"),
        ("DOORDASH*SUPPORT@DOORDASH.COM", "Doordash"),
        ("SQ *GROUNDS CAFE help@groundscafe.ca", "Grounds Cafe"),
        ("TIM HORTONS 4521 YONGE ST TORONTO ON", "Tim Hortons"),
        ("RENT 88 LARKSPUR CRES", "Rent"),
        ("LYFT *RIDE 2W3X4Y5Z6A7B8C9D0E1F2G3H4I5J6K7L8", "Lyft *ride"),
        ("PAYMENT TO TRANSIT 00123 INST 001", "Payment To"),
        ("7-ELEVEN STORE 1234", "7-eleven Store"),
    ],
)
def test_cleanup_drops_what_the_ai_scanner_flags_and_street_addresses(description, expected):
    merchant = clean_merchant(description, Decimal("-1"))
    assert merchant == expected
    assert scanner.kinds(merchant) == []


def test_clean_name_drops_what_the_ai_scanner_flags():
    assert clean_name("support@doordash.com") == ""
    assert clean_name("Uber M5V 2T6") == "Uber"
    assert clean_name("Cafe 88 Larkspur Cres") == "Cafe"


def test_cleaned_merchants_pass_the_account_number_check():
    for text in ["SHOP 12-345-678 TOR", "A 4500 1234 5678 9012", "PAY 416.555.0199"]:
        assert not ACCOUNT_NUMBER_SHAPE.search(clean_merchant(text, Decimal("-1")))


def test_plaid_names_lose_noise():
    assert clean_name("Rogers Acct 123456789") == "Rogers"
    assert clean_name("Uber 1-800-555-0199") == "Uber"
    assert clean_name(None) == ""


@pytest.mark.parametrize(
    "description",
    [
        "[CW] INTERAC E-TRANSFER SENT JANE EXAMPLE",
        "[DS]INTERAC ETRNSFR RECEIVED JANE EXAMPLE",
        "Internet Banking E-TRANSFER Jane Example",
        "Interac e-Transfer to Jane Example",
        "Interac e-Transfer from Jane Example",
        "Received from Jane Example",
        "Sent to Jane Example",
        "INTERAC E-TRANSFER JANE EXAMPLE CA8Nd7f2",
        "JANE EXAMPLE E-TRANSFER",
    ],
)
def test_counterparty_is_the_same_across_wordings(description):
    assert counterparty(description) == "jane example"


@pytest.mark.parametrize("description", ["INTERAC E-TFR", "PIZZA NOVA", "", "E-TRANSFER 12345"])
def test_no_counterparty(description):
    assert counterparty(description) == ""
