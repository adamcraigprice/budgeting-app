"""Fake statements and Plaid payloads for the leak tests, salted with the identifiers and
personal details real ones carry: full card numbers, account, transit and institution numbers,
a SIN, postal codes, emails, phone numbers, long reference codes, people's names and a street
address. All of it is made up (cards are standard test numbers, the SIN is the classic
example).

The CSVs in fixtures/ follow the import parsers' layouts; the PDF is drawn by
apps/imports/tests/pdfs.py; the Plaid payloads use the client dataclasses the fake_plaid
fixture returns."""

import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

from apps.imports.tests.pdfs import BALANCE, DATE, DESCRIPTION, IN, OUT, bank_statement, pdf_bytes
from apps.plaid_sync.tests.conftest import item_info, plaid_account, sync_page, synced

FIXTURES = Path(__file__).parent / "fixtures"
IMPORT_FIXTURES = Path(__file__).resolve().parents[2] / "apps/imports/tests/fixtures"

# Text the scanner can't recognise (names, a street), so the tests look for it directly.
# Compared case-insensitively against everything a prompt carries.
CANARIES = [
    "jordan",
    "quinlan",
    "priya",
    "raman",
    "mateo",
    "okafor",
    "larkspur",
    "jane example",
    "john sample",
]

# Every scanner kind at least one fake input carries (checked by test_inputs_carry_...).
EXPECTED_KINDS = {
    "card_number",
    "sin",
    "transit_institution",
    "postal_code",
    "email",
    "phone",
    "long_digit_string",
    "plaid_token",
    "api_key",
}

# (file, account type) for every CSV: the leak fixtures plus the import tests' own.
CSV_STATEMENTS = [
    (FIXTURES / "bmo_bank.csv", "chequing"),
    (FIXTURES / "bmo_credit_card.csv", "credit_card"),
    (FIXTURES / "cibc_bank.csv", "chequing"),
    (FIXTURES / "cibc_credit_card.csv", "credit_card"),
    (FIXTURES / "wealthsimple_cash.csv", "chequing"),
    (IMPORT_FIXTURES / "bmo_bank.csv", "chequing"),
    (IMPORT_FIXTURES / "bmo_credit_card.csv", "credit_card"),
    (IMPORT_FIXTURES / "cibc_bank.csv", "chequing"),
    (IMPORT_FIXTURES / "cibc_credit_card.csv", "credit_card"),
    (IMPORT_FIXTURES / "wealthsimple_cash.csv", "chequing"),
]

PDF_PREAMBLE = [
    [(40, "Bank of Montreal")],
    [(40, "Jordan Quinlan"), (380, "Account number 00123-004-1234567")],
    [(40, "88 Larkspur Crescent, Toronto ON M4W 1A8")],
    [(40, "jordan.quinlan@example.com"), (380, "Tel. 416-555-0142")],
    [(40, "SIN on file: 046 454 286")],
    [(40, "For the period ending October 31, 2026")],
    None,
]
PDF_ROWS = [
    [(DATE, "Oct 1"), (DESCRIPTION, "Opening balance"), (BALANCE, "2,000.00")],
    [(DATE, "Oct 2"), (DESCRIPTION, "POS PURCHASE PIZZA NOVA #123"), (OUT, "45.67")],
    [(DESCRIPTION, "TORONTO ON M5V 2T6")],
    [(DATE, "Oct 3"), (DESCRIPTION, "E-TRANSFER SENT JORDAN QUINLAN"), (OUT, "200.00")],
    [(DESCRIPTION, "jordan.quinlan@example.com")],
    [(DATE, "Oct 15"), (DESCRIPTION, "PAYROLL DEPOSIT ACME CORP REF 9876543210"), (IN, "2,345.10")],
    [(DATE, "Oct 20"), (DESCRIPTION, "BILL PAYMENT ROGERS 5191000011112222"), (OUT, "80.00")],
    [(DATE, "Oct 22"), (DESCRIPTION, "TRANSFER TO 4111 1111 1111 1111"), (OUT, "300.00")],
    [(DATE, "Oct 24"), (DESCRIPTION, "SHOPPERS DRUG MART 416.555.0199"), (OUT, "12.34")],
    [(DESCRIPTION, "Closing balance"), (BALANCE, "3,407.09")],
    None,
    None,
    [(40, "Questions? Call 1-800-555-0100 or write to help@bmo.example.com.")],
]


def pdf_statement():
    return pdf_bytes(bank_statement(PDF_ROWS, preamble=PDF_PREAMBLE))


def statement_inputs():
    """(name, bytes, account type) for every fake statement."""
    files = [(path.name, path.read_bytes(), kind) for path, kind in CSV_STATEMENTS]
    return [*files, ("bmo_statement.pdf", pdf_statement(), "chequing")]


# --- Plaid ---

ACCESS_TOKEN = f"access-sandbox-{uuid.UUID(int=0x5EED)}"

PLAID_ACCOUNTS = [
    plaid_account(
        "acc-chq",
        name="Jordan Quinlan Chequing 1234567",
        official_name="Gold Chequing 00123-004-1234567",
        mask="4567",
        current=Decimal("2410.55"),
    ),
    plaid_account(
        "acc-cc",
        name="Visa 4111 1111 1111 1111",
        official_name="Priya Raman Infinite Visa",
        mask="1111",
        type="credit",
        subtype="credit card",
        current=Decimal("812.40"),
    ),
]
PLAID_INFO = item_info(institution_name="Tartan-Dominion Bank of Canada transit 00123")

PLAID_TRANSACTIONS = [
    synced(
        "txn-etransfer",
        description="INTERAC E-TRF TO JORDAN QUINLAN 9988776655",
        merchant_name="",
        amount=Decimal("150.00"),
        category_primary="TRANSFER_OUT",
        category_detailed="TRANSFER_OUT_ACCOUNT_TRANSFER",
    ),
    synced(
        "txn-netflix",
        description="NETFLIX.COM 866-579-7172",
        merchant_name="Netflix 866-579-7172",
        amount=Decimal("15.99"),
    ),
    synced(
        "txn-doordash",
        description="DOORDASH*SUPPORT@DOORDASH.COM",
        merchant_name="support@doordash.com",
        amount=Decimal("31.20"),
    ),
    synced(
        "txn-uber",
        description="UBER *TRIP M5V 2T6 HELP.UBER.COM",
        merchant_name="Uber M5V 2T6",
        amount=Decimal("23.40"),
    ),
    synced(
        "txn-card-payment",
        account_id="acc-chq",
        description="PAYMENT TO 4111111111111111",
        merchant_name="",
        amount=Decimal("300.00"),
    ),
    synced(
        "txn-cafe",
        account_id="acc-cc",
        description="SQ *CAFE 88 LARKSPUR CRES",
        merchant_name="Cafe 88 Larkspur Cres",
        amount=Decimal("6.75"),
    ),
    synced(
        "txn-received",
        description="E-TRANSFER RECEIVED FROM MATEO OKAFOR mateo.okafor@example.net",
        merchant_name="Mateo Okafor",
        amount=Decimal("-60.00"),
    ),
    synced(
        "txn-paypal",
        account_id="acc-cc",
        description="PAYPAL *JQUINLAN 4029357733",
        merchant_name="",
        amount=Decimal("40.00"),
    ),
    synced(
        "txn-ref",
        description="AMAZON.CA REF 7Q2W3E4R5T6Y7U8I9O0P1A2S3D4F5G6H7",
        merchant_name="Amazon 7Q2W3E4R5T6Y7U8I9O0P1A2S3D4F5G6H7",
        amount=Decimal("54.99"),
        date=date(2026, 10, 21),
    ),
]


def plaid_pages():
    return [sync_page(added=PLAID_TRANSACTIONS, next_cursor="cursor-1")]


def plaid_raw_texts():
    """Every text field the fake Plaid payloads carry, for the input check."""
    texts = [ACCESS_TOKEN, PLAID_INFO.institution_name]
    for account in PLAID_ACCOUNTS:
        texts += [account.name, account.official_name]
    for row in PLAID_TRANSACTIONS:
        texts += [row.description, row.merchant_name]
    return texts
