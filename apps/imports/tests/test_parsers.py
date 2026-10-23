from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from apps.imports import parsers
from apps.imports.models import Parser
from apps.imports.parsers.base import parse_amount

BANK_HEADER = "First Bank Card,Transaction Type,Date Posted, Transaction Amount,Description"
CARD_HEADER = "Item #,Card #,Transaction Date,Posting Date,Transaction Amount,Description"


def csv_bytes(*lines, encoding="utf-8"):
    return "\r\n".join(lines).encode(encoding)


def test_every_layout_is_a_batch_parser_choice():
    assert {layout.name for layout in parsers.LAYOUTS} <= set(Parser.values)


def test_bmo_bank_rows_keep_date_amount_and_description(bmo_bank_csv):
    result = parsers.parse(bmo_bank_csv)
    assert result.layout.name == "bmo_bank"
    assert result.skipped == 0
    assert len(result.rows) == 6
    first = result.rows[0]
    assert first.date == date(2026, 10, 1)
    assert first.amount == Decimal("-45.67")
    assert first.description == "[DN]PIZZA NOVA #123"
    assert result.rows[2].amount == Decimal("2345.10")


def test_bmo_credit_card_flips_the_sign(bmo_credit_card_csv):
    result = parsers.parse(bmo_credit_card_csv)
    assert result.layout.name == "bmo_credit_card"
    amounts = [row.amount for row in result.rows]
    # Purchases are money out; the payment and the refund are money in.
    assert amounts == [Decimal("-45.67"), Decimal("-1299.00"), Decimal("500.00"), Decimal("20.00")]
    # The transaction date, not the posting date.
    assert result.rows[0].date == date(2026, 10, 1)


@pytest.mark.parametrize("name", ["bmo_bank_csv", "bmo_credit_card_csv"])
def test_card_numbers_never_leave_the_parser(request, name):
    for row in parsers.parse(request.getfixturevalue(name)).rows:
        assert "5000111122223333" not in str(row) and "5191000011112222" not in str(row)


def test_header_without_preamble_and_with_trailing_comma():
    data = csv_bytes(BANK_HEADER + ",", "'1',DEBIT,20261001,-1.00,COFFEE")
    assert parsers.parse(data).rows[0].description == "COFFEE"


def test_lines_that_arent_transactions_are_skipped_and_counted():
    data = csv_bytes(
        CARD_HEADER,
        "1,'1',20261001,20261001,5.00,COFFEE",
        "",
        "Total,,,,5.00,",
        "2,'1',not-a-date,20261001,5.00,TEA",
        "3,'1',20261002,20261002,abc,TEA",
        "4,'1',20261002,20261002,1.234,TOO PRECISE",
        "5,'1',20261002",
    )
    result = parsers.parse(data)
    assert len(result.rows) == 1
    assert result.skipped == 5


def test_windows_1252_files_decode():
    data = csv_bytes(BANK_HEADER, "'1',DEBIT,20261001,-4.50,CAFÉ CRÈME", encoding="cp1252")
    assert parsers.parse(data).rows[0].description == "CAFÉ CRÈME"


def test_utf8_with_byte_order_mark():
    data = b"\xef\xbb\xbf" + csv_bytes(BANK_HEADER, "'1',DEBIT,20261001,-4.50,COFFEE")
    assert parsers.parse(data).layout.name == "bmo_bank"


@pytest.mark.parametrize(
    "data",
    [
        csv_bytes("Date,Amount,Description", "2026-10-01,-1.00,COFFEE"),
        b"\x00\x01\x02 not a csv \xff\xfe",
        b"",
        csv_bytes(*([""] * 25), BANK_HEADER, "'1',DEBIT,20261001,-1.00,COFFEE"),
    ],
)
def test_unrecognised_files_are_rejected(data):
    with pytest.raises(ValidationError, match="isn't a statement layout we recognise"):
        parsers.parse(data)


def test_a_header_with_no_rows_is_rejected():
    with pytest.raises(ValidationError, match="no transactions"):
        parsers.parse(csv_bytes(BANK_HEADER, "", ""))


def test_too_many_rows_is_rejected(monkeypatch):
    monkeypatch.setattr(parsers, "MAX_ROWS", 2)
    rows = [f"'1',DEBIT,2026100{day},-1.00,COFFEE" for day in (1, 2, 3)]
    with pytest.raises(ValidationError, match="more than 2 transactions"):
        parsers.parse(csv_bytes(BANK_HEADER, *rows))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("12.50", Decimal("12.50")),
        (" -1,234.5 ", Decimal("-1234.5")),
        ("$12", Decimal("12")),
        ("(12.00)", Decimal("-12.00")),
        ("1.234", None),
        ("NaN", None),
        ("Infinity", None),
        ("1e13", None),
        ("", None),
    ],
)
def test_parse_amount(text, expected):
    assert parse_amount(text) == expected
