"""What a dropped file is and which account it belongs to (intake.py), the details files give
about their account, and guessing an unknown layout's columns."""

import time
from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.banking import services as banking
from apps.banking.models import Account
from apps.core.audit import Actor
from apps.imports import intake, parsers, services
from apps.imports.models import ColumnMapping, ImportBatch
from apps.imports.parsers import details, pasted, pdf
from apps.imports.parsers.base import parse_amount
from apps.transactions import services as transactions

from . import pdfs
from .conftest import fixture_bytes

# Headerless: date, description, out, in, running balance (as TD's website exports it).
FIVE_COLUMNS = "\r\n".join(
    [
        "09/03/2026,E-TRANSFER ***abc,,120.00,2330.45",
        "09/05/2026,LOBLAWS #1012,64.20,,2266.25",
        "09/09/2026,HYDRO ONE,88.13,,2178.12",
        "09/11/2026,ACME PAYROLL,,1450.00,3628.12",
    ]
).encode()


@pytest.fixture
def actor(alice):
    return Actor.for_user(alice)


def make_account(user, name, type="chequing", **fields):
    return banking.create_account(Actor.for_user(user), user=user, name=name, type=type, **fields)


# --- Amounts and separators ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("−$45.67", "-45.67"),
        ("–12.00", "-12.00"),
        ("1 234,56 $", "1234.56"),
        ("12,34", "12.34"),
        ("(12,34)", "-12.34"),
        ("1,234", "1234"),
        ("1,234,567.89", "1234567.89"),
        ("-45.6700", "-45.67"),
        ("45.671", None),
    ],
)
def test_printed_amounts(text, amount):
    assert parse_amount(text) == (Decimal(amount) if amount else None)


def test_semicolon_and_tab_files_are_split():
    french = b"Date;Description;Montant\r\n2026-09-01;EPICERIE;-12,34\r\n"
    assert parsers.preview_of(french).samples == [["2026-09-01"], ["EPICERIE"], ["-12,34"]]
    pasted = b"Sep 5, 2026\tLOBLAWS, TORONTO, ON\t-$64.20\r\nSep 9, 2026\tHYDRO\t-$88.13\r\n"
    assert [len(samples) for samples in parsers.preview_of(pasted).samples] == [2, 2, 2]


# --- Details ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("number", "last4"),
    [
        ("4500123412341234", "1234"),
        ("4500********1234", "1234"),
        ("'5191230012345678'", "5678"),
        ("1234 5678-901", "8901"),
        ("****", ""),
        ("104", ""),  # a cheque number
        ("", ""),
        (None, ""),
    ],
)
def test_last4(number, last4):
    assert details.last4(number) == last4


@pytest.mark.parametrize(
    ("line", "last4"),
    [
        ("Account number 1234 5678-901", "8901"),
        ("Account number:\x1f1234 5678-901\x1fPage 1 of 4", "8901"),
        ("Card number XXXX XXXX XXXX 4321", "4321"),
        ("Your Visa ending ****9876", "9876"),
        ("Statement period Sep 1 to Sep 30, 2026", ""),
        ("Account summary 2,345.10", ""),
        ("Account 2026-10-31", ""),  # a date
    ],
)
def test_printed_last4(line, last4):
    assert details.printed_last4([line]) == last4


@pytest.mark.parametrize(
    "line",
    [
        "*" * 20_000,
        "** " * 7_000,
        "Card number " + "1" * 20_000 + " -",
        "Card number " + "1 " * 10_000 + "-",
        "Account" + " " * 20_000 + "!",
        "Account " * 2_500,
    ],
)
def test_a_long_line_is_read_at_once(line):
    # A row of asterisks used to take minutes: every way to split it was tried.
    started = time.perf_counter()
    assert details.printed_last4([line]) == ""
    assert time.perf_counter() - started < 2


def steps(*rows):
    return [
        details.RunningBalance(date(2026, 9, day), Decimal(amount), Decimal(balance))
        for day, amount, balance in rows
    ]


def test_closing_balance_in_either_file_order():
    rows = steps((1, "100", "100"), (2, "-30", "70"), (5, "10", "80"))
    assert details.closing(rows) == (Decimal(80), date(2026, 9, 5))
    assert details.closing(rows[::-1]) == (Decimal(80), date(2026, 9, 5))


def test_closing_balance_on_one_day_goes_by_the_arithmetic():
    rows = steps((1, "100", "100"), (1, "-30", "70"), (1, "10", "80"))
    assert details.closing(rows)[0] == Decimal(80)
    assert details.closing(rows[::-1])[0] == Decimal(80)
    # Nothing says which comes last.
    assert details.closing(steps((1, "5", "100"), (1, "7", "300"))) is None
    assert details.closing([]) is None


def test_closing_balance_of_a_debt_is_what_is_owed():
    held = steps((1, "-100", "-100"), (2, "-30", "-130"))
    assert details.closing(held, debt=True)[0] == Decimal(130)
    owed = steps((1, "-100", "100"), (2, "-30", "130"), (3, "200", "-70"))
    assert details.closing(owed, debt=True)[0] == Decimal(-70)


def test_wealthsimple_csv_gives_its_closing_balance(wealthsimple_cash_csv):
    found = parsers.parse(wealthsimple_cash_csv).details
    assert found.balance == Decimal("2825.66") and found.balance_date == date(2026, 10, 31)
    assert found.bank == "Wealthsimple"


def test_card_csvs_give_their_last_4(bmo_credit_card_csv, cibc_credit_card_csv, bmo_bank_csv):
    assert parsers.parse(cibc_credit_card_csv).details.last4 == "1234"
    card = parsers.parse(bmo_credit_card_csv).details
    assert len(card.last4) == 4 and card.account_type == "credit_card"
    # A debit card opens every account it's linked to: it doesn't say which this is.
    assert parsers.parse(bmo_bank_csv).details.last4 == ""


# --- PDF details --------------------------------------------------------------------------------


def row(day, text, out="", into="", balance=""):
    cells = [(pdfs.DATE, day), (pdfs.DESCRIPTION, text)]
    for x, value in ((pdfs.OUT, out), (pdfs.IN, into), (pdfs.BALANCE, balance)):
        if value:
            cells.append((x, value))
    return cells


def test_a_pdf_gives_its_account_and_closing_balance():
    data = pdfs.pdf_bytes(
        pdfs.bank_statement(
            [
                row("Oct 02", "PIZZA NOVA", out="45.67", balance="954.33"),
                row("Oct 15", "PAYROLL", into="1,200.00", balance="2,154.33"),
                row("Oct 31", "Closing balance", balance="2,154.33"),
            ]
        )
    )
    result = parsers.parse(data)
    assert len(result.rows) == 2
    found = result.details
    assert (found.bank, found.last4) == ("BMO", "8901")
    assert (found.balance, found.balance_date) == (Decimal("2154.33"), date(2026, 10, 31))


def test_a_card_pdf_says_what_is_owed_on_its_statement_date_not_its_due_date():
    preamble = [
        [(40, "CIBC")],
        [(40, "Card number XXXX XXXX XXXX 4321")],
        [(40, "Statement date October 20, 2026")],
        [(40, "New balance"), (300, "$1,344.67")],
        [(40, "Minimum payment $10.00"), (300, "Payment due November 12, 2026")],
        None,
    ]
    header = [
        (pdfs.DATE, "Trans date"),
        (pdfs.DESCRIPTION, "Description"),
        (pdfs.OUT, "Amount ($)"),
    ]
    data = pdfs.pdf_bytes(
        pdfs.bank_statement([row("Oct 02", "PIZZA NOVA", out="45.67")], preamble, header)
    )
    result = parsers.parse(data, debt=True)
    assert result.rows[0].amount == Decimal("-45.67")
    found = result.details
    assert (found.account_type, found.last4) == ("credit_card", "4321")
    assert (found.balance, found.balance_date) == (Decimal("1344.67"), date(2026, 10, 20))


def test_a_transfer_from_another_bank_doesnt_name_the_statements_bank():
    """ISSUE-5: the letterhead says whose statement it is, then the footer."""
    transfer = row("Oct 02", "Transfer in from BMO", into="500.00")
    letterhead = [[(40, "Wealthsimple Cash")], [(40, "October 31, 2026")], None]
    data = pdfs.pdf_bytes(pdfs.bank_statement([transfer], letterhead))
    assert pdf.read(data).parser == "wealthsimple_pdf"
    footer = [transfer, None, [(200, "Wealthsimple Payments Inc.")]]
    data = pdfs.pdf_bytes(pdfs.bank_statement(footer, [[(40, "October 31, 2026")], None]))
    assert pdf.read(data).parser == "wealthsimple_pdf"


def test_a_pdf_naming_both_kinds_of_account_says_neither():
    letterhead = [
        [(40, "Tangerine Chequing Account")],
        [(40, "Ask about our savings rates")],
        [(40, "October 31, 2026")],
        None,
    ]
    data = pdfs.pdf_bytes(
        pdfs.bank_statement([row("Oct 02", "Interest paid", into="5.00")], letterhead)
    )
    assert parsers.parse(data).details.account_type == ""


@pytest.mark.parametrize(
    ("line", "amount"),
    [
        ("New balance 1234.56 Minimum payment 25.00", "1234.56"),
        ("New balance $1,234.56 Minimum payment $25.00", "1234.56"),
        ("Closing balance -1234.56", "-1234.56"),
        ("New balance on Oct 31 12.00", "12.00"),
        ("New balance see page 2", None),
    ],
)
def test_the_printed_balance_is_the_amount_after_its_name(line, amount):
    assert pdf.printed_balance([line]) == (Decimal(amount) if amount else None)


def test_a_pdf_from_another_bank_keeps_its_name():
    letterhead = [[(40, "Tangerine Savings")], [(40, "October 31, 2026")], None]
    data = pdfs.pdf_bytes(
        pdfs.bank_statement([row("Oct 02", "Interest paid", into="5.00")], letterhead)
    )
    result = parsers.parse(data)
    assert result.layout.name == "pdf_statement"
    assert (result.details.bank, result.details.account_type) == ("Tangerine", "savings")


# --- Guessing an unknown layout -----------------------------------------------------------------


def test_the_running_balance_proves_a_headerless_file():
    preview = parsers.preview_of(FIVE_COLUMNS)
    guess = preview.guess()
    assert guess == {
        "date_column": 0,
        "date_format": "%m/%d/%Y",
        "description_column": 1,
        "amount_style": "debit_credit",
        "debit_column": 2,
        "credit_column": 3,
        "balance_column": 4,
    }
    assert preview.proves(guess)
    wrong = {"amount_style": "negative_out", "amount_column": 4, "balance_column": 2}
    assert not preview.proves({**guess, **wrong})


def test_a_day_first_file_isnt_read_month_first():
    lines = ["Date,Details,Amount"] + [f"0{day}/09/2026,SHOP,-1.00" for day in range(1, 9)]
    # Every row fits both; month first would spread a week over eight months.
    assert parsers.preview_of("\r\n".join(lines).encode()).guess()["date_format"] == "%d/%m/%Y"


def test_mostly_positive_amounts_are_spending():
    lines = [
        "Transaction Date,Description,Amount",
        "2026-09-01,SHOP,12.00",
        "2026-09-02,CAFE,4.50",
        "2026-09-03,PAYMENT,-100.00",
        "2026-09-04,GROCER,80.10",
        "Total,,-3.40",
    ]
    guess = parsers.preview_of("\r\n".join(lines).encode()).guess()
    assert guess["amount_style"] == "positive_out"


@pytest.mark.django_db
def test_cheque_and_account_numbers_arent_amounts(alice):
    lines = [
        "Account Type,Account Number,Transaction Date,Cheque Number,Description 1,CAD$",
        "Chequing,01234-1234567,9/1/2026,,PAYROLL,1200.00",
        "Chequing,01234-1234567,9/2/2026,104,CHEQUE,-650.00",
        "Chequing,01234-1234567,9/3/2026,,HYDRO,-88.13",
    ]
    data = "\r\n".join(lines).encode()
    guess = parsers.preview_of(data).guess()
    assert (guess["date_column"], guess["description_column"], guess["amount_column"]) == (2, 4, 5)
    found = intake.inspect(alice, data)
    assert found.details.last4 == "4567" and len(found.rows) == 3


@pytest.mark.django_db
def test_a_file_with_nothing_in_it_is_refused(alice):
    with pytest.raises(ValidationError, match="recognise any transactions"):
        intake.inspect(alice, b"hello there, nothing to see\r\nat all, in here\r\n")


@pytest.mark.django_db
def test_columns_arent_asked_for_when_none_can_be_a_date(alice):
    with pytest.raises(ValidationError, match="a date with its year"):
        intake.inspect(alice, b"Day,What,Amount\r\nTuesday,LCBO,22.40\r\n")


ONE_CELL_A_LINE = "\n".join(
    ["Dec 23, 2026", "LCBO WATERLOO", "$22.40"]
    + ["Dec 24, 2026", "INDIGO", "$34.99"]
    + ["Dec 24, 2026", "HYDRO", "$8.00", ""]
)
PASTED = {
    "one cell a line": ONE_CELL_A_LINE,
    "with the page's headings": "Transactions\nDate\nDetails\nAmount\n" + ONE_CELL_A_LINE,
    "with blank lines": ONE_CELL_A_LINE.replace("\n", "\r\n\r\n"),
    "spaces between columns": "Dec 23, 2026   LCBO WATERLOO   $ 22.40\n"
    "Dec 24, 2026   INDIGO   $ 34.99\nDec 24, 2026   HYDRO   $ 8.00",
    "one space": "Date Details Amount\n2026-12-23 LCBO WATERLOO 22.40\n2026-12-24 INDIGO 34.99\n"
    "2026-12-24 HYDRO 8.00",
}


@pytest.mark.django_db
@pytest.mark.parametrize("text", PASTED.values(), ids=PASTED)
def test_rows_copied_from_a_web_page_are_read(alice, text):
    found = intake.inspect(alice, text.encode())
    assert [(row.date, row.description, row.amount) for row in found.rows] == [
        (date(2026, 12, 23), "LCBO WATERLOO", Decimal("-22.40")),
        (date(2026, 12, 24), "INDIGO", Decimal("-34.99")),
        (date(2026, 12, 24), "HYDRO", Decimal("-8.00")),
    ]


@pytest.mark.django_db
def test_a_date_over_several_pasted_rows_counts_for_each(alice):
    text = "Dec 23, 2026\nLCBO\n-$22.40\n$977.60\nREFUND\n$5.00\n$982.60\n"
    text += "Dec 24, 2026\nINDIGO\n− $34.99\n$947.61\n"
    found = intake.inspect(alice, text.encode())
    assert [(row.date.day, row.amount) for row in found.rows] == [
        (23, Decimal("-22.40")),
        (23, Decimal("5.00")),
        (24, Decimal("-34.99")),
    ]
    assert found.proven


@pytest.mark.django_db
@pytest.mark.parametrize(
    "text",
    [
        "Dec 23\nLCBO WATERLOO\n$22.40\n",  # no year
        "2026-12-23 LCBO 22.40\nPending\n2026-12-24 INDIGO 34.99\n",  # a row we'd lose
        "Dec 23, 2026\nLCBO\n$22.40\nDec 24, 2026\nINDIGO\n$34.99\n$900.00\n",  # uneven
    ],
)
def test_pasted_rows_that_cant_be_told_apart_are_refused(alice, text):
    assert pasted.rows(text) is None


THREE_PURCHASES = "2026-12-03 TIM HORTONS $5.00\n2026-12-02 LCBO $22.40\n2026-12-01 METRO $6.10\n"
THREE_CELLS = "2026-12-03\nTIM HORTONS\n$5.00\n2026-12-02\nLCBO\n$22.40\n2026-12-01\nMETRO\n$6.10\n"


@pytest.mark.parametrize(
    "text, line",
    [
        (THREE_PURCHASES + "2026-11-30 LOBLAWS 60\n", "2026-11-30 LOBLAWS 60"),
        (THREE_PURCHASES + "2026-11-30 HOLD\nPage 1 of 3\n", "2026-11-30 HOLD"),
        ("2026-12-04 LOBLAWS 60\n" + THREE_PURCHASES, "2026-12-04 LOBLAWS 60"),
        (THREE_PURCHASES + "2026-11-30 LOBLAWS 60\n2026-11-29 A $1.00", "2026-11-30 LOBLAWS 60"),
        (
            "2026-12-04 TIM $5.00 $95.00\n2026-12-03 LCBO $10.00 $100.00\n"
            "2026-12-02 HYDRO $90.00 $110.00\n2026-12-01 OPENING BALANCE $200.00\n",
            "2026-12-01 OPENING BALANCE $200.00",
        ),
        (THREE_CELLS + "2026-11-30\nLOBLAWS\n60\n", "2026-11-30 LOBLAWS 60"),
        (THREE_CELLS + "2026-11-30 LOBLAWS $60.00\n", "2026-11-30 LOBLAWS $60.00"),
        (THREE_CELLS + "2026-11-30\n", "2026-11-30"),
        ("2026-12-04 LOBLAWS $60.00\n" + THREE_CELLS, "2026-12-04 LOBLAWS $60.00"),
        ("2026-12-04\nLOBLAWS\n60\n" + THREE_CELLS, "2026-12-04 LOBLAWS 60"),
    ],
)
def test_a_pasted_line_with_a_date_is_never_left_out_quietly(text, line):
    with pytest.raises(ValidationError) as refused:
        parsers.preview_of(text.encode())
    assert f'We can\'t read this line: "{line}".' in refused.value.messages[0]


def test_an_unread_line_is_named_without_its_account_number():
    with pytest.raises(ValidationError) as refused:
        parsers.preview_of(f"{THREE_PURCHASES}2026-11-30 CARD 4500123412341234 60\n".encode())
    assert "4500123412341234" not in refused.value.messages[0]


@pytest.mark.django_db
@pytest.mark.parametrize("rows", [THREE_PURCHASES, THREE_CELLS], ids=["a line each", "cells"])
def test_what_a_page_prints_around_its_table_goes_by_quietly(alice, rows):
    text = "My Visa\nBalance $120.50\nDate Details Amount\n" + rows
    for after in ("Total $33.50\n", "Total\n$33.50\n", "Closing balance\n$120.50\n"):
        found = intake.inspect(alice, f"{text}{after}Page 1 of 3\n1\n2\nNext\n".encode())
        assert [(row.description, row.amount) for row in found.rows] == [
            ("TIM HORTONS", Decimal("-5.00")),
            ("LCBO", Decimal("-22.40")),
            ("METRO", Decimal("-6.10")),
        ]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "text, amounts",
    [
        (
            THREE_PURCHASES + "2026-12-01 PAYMENT THANK YOU $500.00 CR",
            ["-5", "-22.4", "-6.1", "500"],
        ),
        ("2026-12-02 PAYMENT $500.00CR\n2026-12-01 TIM 5.00", ["500", "-5"]),
        ("2026-12-02 PAYMENT 500.00 cr\n2026-12-01 REFUND $5.00 CR", ["500", "5"]),
        ("2026-12-02 PAYROLL $900.00\n2026-12-01 TIM $5.00 DR", ["900", "-5"]),
        ("2026-12-02 PAYROLL $900.00 CR\n2026-12-01 TIM $5.00 DB", ["900", "-5"]),
        ("2026-12-02 PAYROLL $900.00 CR\n2026-12-01 TIM -$5.00", ["900", "-5"]),
        (THREE_CELLS + "2026-12-01\nPAYMENT\n$500.00\nCR\n", ["-5", "-22.4", "-6.1", "500"]),
        ("2026-12-01 PAYMENT $500.00 CR $40.00 CR\n2026-12-01 TIM $5.00 $540.00", ["500", "-5"]),
    ],
)
def test_a_credit_mark_on_a_page_is_money_in(alice, text, amounts):
    found = intake.inspect(alice, text.encode())
    assert [row.amount for row in found.rows] == [Decimal(amount) for amount in amounts]


# --- Matching -----------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_last_4_digits_decide(alice):
    make_account(alice, "Old Visa", "credit_card", last4="9999", institution_name="CIBC")
    visa = make_account(alice, "Visa", "credit_card", last4="1234", institution_name="CIBC")
    match = intake.inspect(alice, fixture_bytes("cibc_visa.qfx")).match
    assert (match.account, match.sure) == (visa, True) and "1234" in match.reason


@pytest.mark.django_db
def test_an_account_with_another_number_is_never_matched(alice):
    make_account(alice, "Old Visa", "credit_card", last4="9999", institution_name="CIBC")
    found = intake.inspect(alice, fixture_bytes("cibc_visa.qfx"))
    assert found.match.account is None
    # It could be the same card with a new number, so it asks.
    assert not found.match.new and "ends in 1234, and none of yours does" in found.match.reason


@pytest.mark.django_db
def test_a_file_none_of_the_accounts_fits_opens_a_new_one(alice):
    assert intake.inspect(alice, fixture_bytes("cibc_visa.qfx")).match.new
    make_account(alice, "Chequing", institution_name="BMO")
    found = intake.inspect(alice, fixture_bytes("cibc_visa.qfx"))
    assert (found.match.account, found.match.new) == (None, True)
    assert found.match.reason == (
        "None of your accounts fits this CIBC credit card file, so it opens a new one"
    )
    new = found.new_account
    assert (new.name, new.type, new.institution_name) == ("CIBC credit card", "credit_card", "CIBC")


@pytest.mark.django_db
def test_the_only_account_that_fits(alice):
    make_account(alice, "Chequing", institution_name="CIBC")
    make_account(alice, "Mastercard", "credit_card", institution_name="BMO Bank of Montreal")
    make_account(alice, "Visa USD", "credit_card", institution_name="CIBC", currency="USD")
    visa = make_account(alice, "Visa", "credit_card", institution_name="CIBC")
    match = intake.inspect(alice, fixture_bytes("cibc_visa.qfx")).match
    assert (match.account, match.sure) == (visa, True)
    assert match.reason == "Your only CIBC credit card"


@pytest.mark.django_db
def test_two_accounts_that_fit_are_not_guessed_between(alice, bmo_bank_csv):
    make_account(alice, "Chequing", institution_name="BMO")
    make_account(alice, "Bills", institution_name="BMO")
    match = intake.inspect(alice, bmo_bank_csv).match
    assert match.account is None and match.reason == "It could be more than one of your accounts"


@pytest.mark.django_db
def test_transactions_already_there_say_which_account(alice, actor, bmo_bank_csv):
    make_account(alice, "Chequing", institution_name="BMO")
    bills = make_account(alice, "Bills", institution_name="BMO")
    batch = services.create_batch(actor, bills, bmo_bank_csv)
    services.confirm_group(actor, batch.group)
    services.undo_batch(actor, batch)  # so no earlier import gives it away
    for each in parsers.parse(bmo_bank_csv).rows[:3]:
        transactions.create_transaction(
            actor, account=bills, date=each.date, amount=each.amount, merchant_name="X"
        )
    found = intake.inspect(alice, bmo_bank_csv)
    assert found.match.account == bills and found.already == 3
    assert found.match.reason == "It matches transactions in this account"


@pytest.mark.django_db
def test_the_last_file_like_it_says_which_account(alice, actor, bmo_bank_csv):
    chequing = make_account(alice, "Chequing", institution_name="BMO")
    bills = make_account(alice, "Bills", institution_name="BMO")
    services.create_batch(actor, bills, bmo_bank_csv)
    later = bmo_bank_csv.replace(b"202610", b"202611")
    match = intake.inspect(alice, later).match
    assert match.account == bills and not match.sure  # Chequing's files look the same
    assert match.reason == "Your last file like this went here. Check it's the right one"
    banking.set_archived(actor, chequing, True)
    match = intake.inspect(alice, later).match
    assert (match.account, match.sure) == (bills, True)


def file_says(**fields):
    return details.Details(**{"bank": "BMO", "currency": "CAD", **fields})


@pytest.mark.django_db
def test_the_number_outranks_the_type_a_pdf_seems_to_be(alice):
    chequing = make_account(alice, "Chequing", last4="1111", institution_name="BMO")
    make_account(alice, "Savings", "savings", institution_name="BMO")
    match = intake.match_account(alice, [], file_says(account_type="savings", last4="1111"))
    assert match.account == chequing and not match.sure
    assert match.reason == "The number ends in 1111. Check it's the right one"
    match = intake.match_account(alice, [], file_says(last4="1111"))
    assert (match.account, match.sure) == (chequing, True)


@pytest.mark.django_db
def test_a_card_file_never_goes_to_a_loan(alice):
    make_account(alice, "Mortgage", "loan", institution_name="BMO")
    card = file_says(account_type="credit_card")
    assert intake.match_account(alice, [], card).account is None
    line = make_account(alice, "Line", "line_of_credit", institution_name="BMO")
    match = intake.match_account(alice, [], card)
    assert match.account == line and not match.sure


@pytest.mark.django_db
def test_a_file_waiting_for_review_says_its_accounts_number(alice, actor):
    visa = make_account(alice, "Visa", "credit_card", institution_name="CIBC")
    data = fixture_bytes("cibc_visa.qfx")
    services.create_batch(actor, visa, data)
    same = intake.inspect(alice, data).match
    assert same.account == visa and not same.sure and "1234" in same.reason
    # Another card's file isn't for this account, whatever went there last.
    other = intake.inspect(alice, data.replace(b"4500123412341234", b"4500123412349999")).match
    assert other.account is None


@pytest.mark.django_db
def test_a_discarded_or_undone_file_leaves_no_number_behind(alice, actor):
    wrong = make_account(alice, "Old Visa", "credit_card", institution_name="CIBC")
    right = make_account(alice, "Visa", "credit_card", institution_name="CIBC")
    data = fixture_bytes("cibc_visa.qfx")

    def number(account):
        return Account.objects.get(pk=account.pk).last4

    services.discard_batch(actor, services.create_batch(actor, wrong, data))
    assert number(wrong) == "" and intake.inspect(alice, data).match.account is None

    batch = services.create_batch(actor, wrong, data)
    services.confirm_group(actor, batch.group)
    assert number(wrong) == "1234"
    batch.refresh_from_db()
    services.undo_batch(actor, batch)
    assert number(wrong) == "" and intake.inspect(alice, data).match.account is None

    services.confirm_group(actor, services.create_batch(actor, right, data).group)
    match = intake.inspect(alice, data).match
    assert (match.account, match.sure) == (right, True)


@pytest.mark.django_db
def test_undo_keeps_a_number_the_user_typed(alice, actor):
    visa = make_account(alice, "Visa", "credit_card", last4="1234", institution_name="CIBC")
    batch = services.create_batch(actor, visa, fixture_bytes("cibc_visa.qfx"))
    services.confirm_group(actor, batch.group)
    services.undo_batch(actor, batch)
    visa.refresh_from_db()
    assert visa.last4 == "1234"


@pytest.mark.django_db
def test_only_the_users_own_active_accounts_are_matched(alice, bob):
    make_account(bob, "Visa", "credit_card", last4="1234", institution_name="CIBC")
    old = make_account(alice, "Visa", "credit_card", last4="1234", institution_name="CIBC")
    banking.set_archived(Actor.for_user(alice), old, True)
    assert intake.inspect(alice, fixture_bytes("cibc_visa.qfx")).match.account is None


@pytest.mark.django_db
def test_an_activity_export_goes_to_the_only_investment_account(alice, wealthsimple_activity_csv):
    make_account(alice, "Cash", "savings", institution_name="Wealthsimple")
    tfsa = make_account(alice, "TFSA", "tfsa", institution_name="Wealthsimple")
    found = intake.inspect(alice, wealthsimple_activity_csv)
    assert found.match.account == tfsa and found.kind == "activity" and found.new_account is None


# --- The upload page's endpoints ----------------------------------------------------------------


@pytest.fixture
def client_alice(client, alice):
    client.force_login(alice)
    return client


def post(client, url, data, name="statement.csv", **fields):
    return client.post(reverse(url), {"file": SimpleUploadedFile(name, data), **fields})


def test_check_describes_a_file_and_saves_nothing(client_alice, alice):
    visa = make_account(alice, "Visa", "credit_card", institution_name="CIBC")
    answer = post(client_alice, "import_check", fixture_bytes("cibc_visa.qfx")).json()
    assert answer["account"] == str(visa.pk) and answer["sure"]
    assert (answer["rows"], answer["dates"]) == (3, "Oct 1 to Oct 5, 2026")
    assert (answer["money_out"], answer["money_in"]) == ("$1,344.67", "$500.00")
    assert answer["balance"] == "$844.67 on Oct 15"
    assert not answer["needs_mapping"] and "mapping_html" not in answer
    assert "4500123412341234" not in str(answer)
    assert not ImportBatch.objects.exists()


def test_check_shows_how_an_unknown_file_reads(client_alice):
    answer = post(client_alice, "import_check", FIVE_COLUMNS, panel="3").json()
    assert answer["needs_mapping"] and answer["proven"] and 'id="id_map3_' in answer["mapping_html"]
    assert answer["examples"][1] == {"date": "Sep 5, 2026", "text": "Loblaws", "amount": "−$64.20"}
    assert not ColumnMapping.objects.exists()


CARD_PAGE = (
    "Dec 3, 2026\tTIM HORTONS\t$5.00\nDec 2, 2026\tLCBO\t$22.40\nDec 1, 2026\tMETRO\t$6.10\n"
)
BANK_PAGE = "Dec 3, 2026\tRENT\t-$780.00\nDec 2, 2026\tPAYROLL\t$1500.00\n"


def paste(client, url, text, answers=None, **fields):
    """What the page's box sends, with the mapping form's `answers` once it has shown them."""
    if answers is not None:
        names = answers.pop("names", [f"Column {i + 1}" for i in range(3)])
        fields |= {f"map-name_{i}": name for i, name in enumerate(names)}
        fields |= {f"map-{key}": value for key, value in answers.items() if value is not None}
        fields["mapping"] = "1"
    return post(client, url, text.encode(), name="Pasted rows.txt", pasted="1", **fields)


@pytest.mark.parametrize("separator", ["\t", "  "])
def test_pasted_rows_are_shown_even_when_a_saved_mapping_fits(client_alice, alice, separator):
    card_page, bank_page = CARD_PAGE.replace("\t", separator), BANK_PAGE.replace("\t", separator)
    visa = make_account(alice, "Visa", "credit_card")
    guess = parsers.preview_of(card_page.encode(), copied=True).guess()
    assert guess["amount_style"] == "positive_out"
    names = ["Date", "What", "Amount"]
    paste(client_alice, "import_upload_file", card_page, {**guess, "names": names}, account=visa.pk)
    card = ColumnMapping.objects.get()
    # A page that counts the other way starts from the saved answers, and says how it reads.
    answer = paste(client_alice, "import_check", bank_page).json()
    assert answer["needs_mapping"] and 'value="What"' in answer["mapping_html"]
    assert [row["amount"] for row in answer["examples"]] == ["$780.00", "−$1,500.00"]
    assert answer["reason"] == "Your last file like this went here"
    again = {**guess, "amount_style": "negative_out", "names": names}
    again = paste(client_alice, "import_check", bank_page, again).json()
    assert [row["amount"] for row in again["examples"]] == ["−$780.00", "$1,500.00"]
    assert again["reason"] == answer["reason"]
    # In and out are swapped: the card's answers stay as they were, next to these.
    chequing = make_account(alice, "Chequing")
    swapped = {**guess, "amount_style": "negative_out", "names": names}
    paste(client_alice, "import_upload_file", bank_page, swapped, account=chequing.pk)
    batch = ImportBatch.objects.get(account=chequing)
    assert [row.amount for row in batch.rows.all()] == [Decimal("-780.00"), Decimal("1500.00")]
    assert ColumnMapping.objects.count() == 2 and batch.mapping != card
    # Next time each page starts from the answers that count its way, and none is saved twice.
    for text, style in ((card_page, "positive_out"), (bank_page, "negative_out")):
        found = intake.inspect(alice, text.encode(), copied=True)
        assert found.guess["amount_style"] == style and found.needs_mapping
    paste(client_alice, "import_upload_file", card_page, {**guess, "names": names}, account=visa.pk)
    assert ColumnMapping.objects.count() == 2


def test_pasted_rows_never_go_in_unseen(client_alice, alice):
    chequing = make_account(alice, "Chequing")
    guess = parsers.preview_of(CARD_PAGE.encode(), copied=True).guess()
    paste(client_alice, "import_upload_file", CARD_PAGE, guess, account=chequing.pk)
    refused = paste(client_alice, "import_upload_file", BANK_PAGE, account=chequing.pk)
    assert refused.status_code == 400 and "mapping_html" in refused.json()
    # A file with the same columns is still read the way the mapping says (2026-10-23).
    assert not post(client_alice, "import_check", CARD_PAGE.encode()).json()["needs_mapping"]


def test_swapping_pasted_rows_leaves_the_files_mapping_alone(client_alice, alice):
    file = "Date,What,Amount\n2026-12-03,TIM,5.00\n2026-12-02,LCBO,22.40\n2026-12-01,METRO,6.10\n"
    chequing = make_account(alice, "Chequing")
    guess = parsers.preview_of(file.encode()).guess()
    services.create_batch(Actor.for_user(alice), chequing, file.encode(), mapping=guess)
    page = "Date\tWhat\tAmount\n2026-12-03\tRENT\t-780.00\n2026-12-02\tPAYROLL\t1500.00\n"
    swapped = {**guess, "amount_style": "negative_out"}
    paste(client_alice, "import_upload_file", page, swapped, account=chequing.pk)
    batch = ImportBatch.objects.first()
    assert (batch.rows.first().amount, batch.mapping) == (Decimal("-780.00"), None)
    assert ColumnMapping.objects.get().amount_style == "positive_out"


@pytest.mark.django_db
def test_a_copied_table_is_read_with_its_marks_and_nothing_missing(alice):
    marked = CARD_PAGE + "Dec 1, 2026\tPAYMENT\t$ 500.00 CR\n\t\tTotal\t$33.50\n"
    found = intake.inspect(alice, marked.encode(), copied=True)
    assert [row.amount for row in found.rows][-2:] == [Decimal("-6.10"), Decimal("500.00")]
    with pytest.raises(ValidationError, match='this line: "Nov 30, 2026 HYDRO pending"'):
        intake.inspect(alice, f"{CARD_PAGE}Nov 30, 2026\tHYDRO\tpending\n".encode(), copied=True)


NEWEST_FIRST = ["2026-12-03 TIM $5.00 $95.00", "2026-12-02 PAYROLL $60.00 $100.00"]
NEWEST_FIRST += ["2026-12-01 METRO $6.00 $40.00"]
BALANCES = {
    "newest first": "\n".join(NEWEST_FIRST),
    "oldest first": "\n".join(reversed(NEWEST_FIRST)),
    "one day": "\n".join(line.replace("-03", "-02").replace("-01", "-02") for line in NEWEST_FIRST),
    "a cell a line": "\n".join(NEWEST_FIRST).replace(" ", "\n"),
    "tabs": "Date\tDetails\tAmount\tBalance\n" + "\n".join(NEWEST_FIRST).replace(" ", "\t"),
    "tabs and an opening balance": "\n".join(NEWEST_FIRST).replace(" ", "\t")
    + "\n2026-11-30\tOPENING BALANCE\t\t$46.00",
}


@pytest.mark.django_db
@pytest.mark.parametrize("text", BALANCES.values(), ids=BALANCES)
def test_a_pasted_running_balance_says_what_came_in(alice, text):
    found = intake.inspect(alice, text.encode(), copied=True)
    assert {row.description: row.amount for row in found.rows} == {
        "TIM": Decimal("-5.00"),
        "PAYROLL": Decimal("60.00"),
        "METRO": Decimal("-6.00"),
    }


@pytest.mark.django_db
def test_a_pasted_balance_gives_the_closing_balance_too(alice):
    found = intake.inspect(alice, BALANCES["newest first"].encode(), copied=True)
    assert found.proven
    assert (found.details.balance, found.details.balance_date.day) == (Decimal("95.00"), 3)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "text, amounts",
    [
        # The page's own signs, on an account that mostly takes money in.
        ("2026-12-04 PAY 10.00 65.00\n2026-12-03 PAY 20.00 55.00\n2026-12-02 PAY 30.00 35.00\n"
         "2026-12-01 ATM -5.00 5.00", ["10", "20", "30", "-5"]),
        # An opening balance settles the oldest row.
        ("2026-12-02\tPAY\t$10.00\t$60.00\n2026-12-01\tPAY\t$20.00\t$50.00\n"
         "2026-11-30\tOPENING BALANCE\t\t$30.00", ["10", "20"]),
        # Either order adds up on one day, or neither: nothing to go by.
        ("2026-12-02 A $5.00 $95.00\n2026-12-02 B $5.00 $90.00", ["5", "5"]),
        ("2026-12-02 A $5.00 $95.00\n2026-12-01 B $6.00 $70.00", ["5", "6"]),
    ],
)  # fmt: skip
def test_signs_come_from_a_balance_only_when_it_adds_up(alice, text, amounts):
    found = intake.inspect(alice, text.encode(), copied=True)
    assert [row.amount for row in found.rows] == [Decimal(amount) for amount in amounts]


@pytest.mark.django_db
def test_a_blank_balance_on_a_copied_row_isnt_another_banks_layout(alice):
    text = "2026-12-02\tREFUND\t$5.00\t\n2026-12-01\tTIM\t-$5.00\t$95.00\n"
    found = intake.inspect(alice, text.encode(), copied=True)
    assert found.needs_mapping
    assert [row.amount for row in found.rows] == [Decimal("5.00"), Decimal("-5.00")]


@pytest.mark.django_db
def test_a_files_signs_are_still_read_the_same_way(alice):
    file = "\n".join(NEWEST_FIRST).replace(" ", ",").encode()
    found = intake.inspect(alice, file)
    assert [row.amount for row in found.rows] == [Decimal("-5"), Decimal("-60"), Decimal("-6")]


@pytest.mark.django_db
def test_the_last_pasted_row_is_shown_with_the_first_ones(alice):
    # Its sign is the one no balance settles.
    lines = [f"2026-12-{day:02} SHOP{day} $1.00 ${100 + day}.00" for day in range(9, 0, -1)]
    found = intake.inspect(alice, "\n".join(lines).encode(), copied=True)
    assert [day.day for day, _, _ in found.examples()] == [9, 8, 7, 6, 1]


def test_check_reads_a_file_again_with_changed_columns(client_alice):
    guess = parsers.preview_of(FIVE_COLUMNS).guess()
    fields = {f"map-{name}": value for name, value in guess.items()}
    fields |= {f"map-name_{i}": f"Column {i}" for i in range(5)}
    swapped = {"map-debit_column": 3, "map-credit_column": 2}
    answer = post(
        client_alice, "import_check", FIVE_COLUMNS, mapping="1", **{**fields, **swapped}
    ).json()
    assert answer["examples"][1]["amount"] == "$64.20"
    assert "mapping_html" not in answer
    bad = post(client_alice, "import_check", FIVE_COLUMNS, mapping="1", **{"map-date_column": ""})
    assert bad.status_code == 400 and bad.json()["errors"]


def test_check_errors_are_json(client_alice):
    assert post(client_alice, "import_check", b"nothing, here").status_code == 400
    assert client_alice.post(reverse("import_check")).status_code == 400
    assert client_alice.get(reverse("import_check")).status_code == 405


def test_upload_with_no_account_goes_where_it_plainly_belongs(client_alice, alice):
    visa = make_account(alice, "Visa", "credit_card", institution_name="CIBC")
    response = post(client_alice, "import_upload_file", fixture_bytes("cibc_visa.qfx"))
    assert response.status_code == 200, response.json()
    batch = ImportBatch.objects.get()
    assert batch.account == visa and batch.parser == "ofx" and batch.bank == "CIBC"
    # Confirmed, the pairing is the user's, so the next file finds the account by its number.
    visa.refresh_from_db()
    assert visa.last4 == ""
    services.confirm_group(Actor.for_user(alice), batch.group)
    visa.refresh_from_db()
    assert visa.last4 == "1234"


def test_upload_with_no_account_asks_when_it_could_be_two(client_alice, alice, bmo_bank_csv):
    make_account(alice, "Chequing", institution_name="BMO")
    make_account(alice, "Bills", institution_name="BMO")
    assert not post(client_alice, "import_check", bmo_bank_csv).json()["opens_new"]
    response = post(client_alice, "import_upload_file", bmo_bank_csv)
    assert response.status_code == 400
    assert response.json()["errors"] == ["Pick the account this statement is for."]
    assert not ImportBatch.objects.exists()


NEW = {"new_name": "Everyday Visa", "new_type": "credit_card", "new_institution": "CIBC"}


def test_upload_can_open_a_new_account(client_alice, alice):
    answer = post(client_alice, "import_upload_file", fixture_bytes("cibc_visa.qfx"), **NEW).json()
    account = Account.objects.get()
    assert account.user == alice and account.name == "Everyday Visa"
    assert answer["account"] == {"id": str(account.pk), "name": str(account)}
    batch = ImportBatch.objects.get()
    assert (batch.closing_balance, batch.closing_date) == (Decimal("844.67"), date(2026, 10, 15))
    assert (batch.last4, batch.covers_to) == ("1234", date(2026, 10, 15))


def open_new(client, data=None, name="Everyday Visa"):
    data = data or fixture_bytes("cibc_visa.qfx")
    post(client, "import_upload_file", data, **{**NEW, "new_name": name})
    return ImportBatch.objects.first()


def test_discarding_a_file_takes_back_the_account_opened_for_it(client_alice):
    batch = open_new(client_alice)
    url = reverse("import_discard", kwargs={"pk": batch.pk})
    assert "Everyday Visa was opened for this file" in client_alice.get(url).content.decode()
    page = client_alice.post(url, follow=True)
    assert "Everyday Visa went too." in page.content.decode()
    assert not Account.objects.exists() and not ImportBatch.objects.exists()


def test_undoing_an_import_takes_back_the_account_opened_for_it(client_alice, alice):
    batch = open_new(client_alice)
    services.confirm_group(
        Actor.for_user(alice), batch.group, closing={batch.pk: Decimal("844.67")}
    )
    url = reverse("import_undo", kwargs={"pk": batch.pk})
    assert (
        "Everyday Visa ····1234 was opened for this import"
        in client_alice.get(url).content.decode()
    )
    client_alice.post(url)
    assert not Account.objects.exists()


def test_an_account_with_anything_else_in_it_stays(client_alice, alice):
    from apps.banking import services as banking

    actor = Actor.for_user(alice)
    first = open_new(client_alice)
    second = services.create_batch(actor, first.account, fixture_bytes("cibc_credit_card.csv"))
    services.discard_batch(actor, first)
    assert Account.objects.exists()  # another file is waiting in it
    banking.record_balance(actor, first.account, date(2026, 1, 1), Decimal("5.00"))
    url = reverse("import_discard", kwargs={"pk": second.pk})
    assert "was opened for" not in client_alice.get(url).content.decode()
    client_alice.post(url)
    assert Account.objects.exists()  # and now a balance the user typed


def test_an_account_made_by_hand_outlives_its_files(client_alice, alice):
    batch = services.create_batch(
        Actor.for_user(alice),
        make_account(alice, "Visa", "credit_card"),
        fixture_bytes("cibc_visa.qfx"),
    )
    client_alice.post(reverse("import_discard", kwargs={"pk": batch.pk}))
    assert Account.objects.exists() and ImportBatch.objects.exists()


def test_a_file_that_cant_be_read_opens_no_account(client_alice):
    response = post(client_alice, "import_upload_file", b"nothing, here", **NEW)
    assert response.status_code == 400 and not Account.objects.exists()
    nameless = {**NEW, "new_name": ""}
    response = post(client_alice, "import_upload_file", fixture_bytes("cibc_visa.qfx"), **nameless)
    assert response.json()["errors"] == ["Name the new account."]
    assert not Account.objects.exists()


def test_a_fully_masked_card_number_still_marks_a_cibc_card_file():
    data = b"2026-03-01,LAZEEZ SHAWARMA WATERLOO ON,36.61,,XXXX********XXXX\r\n"
    result = parsers.parse(data)
    assert result.layout.name == "cibc_credit_card"
    assert result.details.last4 == ""


def test_the_form_alone_for_a_file_dropped_on_another_page(client_alice, alice, bob):
    from apps.banking import services as banking
    from apps.core.audit import Actor

    banking.create_account(Actor.for_user(alice), name="My chequing", type="chequing")
    banking.create_account(Actor.for_user(bob), name="Bob's chequing", type="chequing")
    page = client_alice.get(reverse("import_intake")).content.decode()
    assert 'class="intake"' in page and "<html" not in page and "csrfmiddlewaretoken" in page
    assert "My chequing" in page and "Bob" not in page
    assert client_alice.post(reverse("import_intake")).status_code == 405


# --- Files that aren't statements ---------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("name", "data", "words"),
    [
        ("empty.csv", b"", "This file is empty. Download it from your bank again."),
        ("IMG_1.png", b"\x89PNG\r\n\x1a\n" + b"\0" * 40, "This is a picture"),
        ("IMG_1.HEIC", b"\0\0\0\x18ftypheic" + b"\0" * 40, "This is a picture"),
        ("note.txt", b"hello this is a note about lunch\nnothing here\n", "any transactions"),
    ],
)
@pytest.mark.parametrize("url", ["import_check", "import_upload_file"])
def test_a_file_that_isnt_a_statement_says_what_to_do(client, alice, url, name, data, words):
    client.force_login(alice)
    response = client.post(reverse(url), {"file": SimpleUploadedFile(name, data)})
    assert response.status_code == 400
    assert words in response.json()["errors"][0] and "ownload" in response.json()["errors"][0]
