"""The PDF statement reader (parsers/pdf.py), the pdf_layout command and PDFs through the import
pipeline. The statements are fake, drawn by pdfs.py, not real banks' layouts."""

import io
from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.core.audit import Actor
from apps.imports import parsers, services
from apps.imports.models import ColumnMapping, Parser
from apps.imports.parsers import pdf

from .pdfs import BALANCE, DATE, DESCRIPTION, IN, OUT, bank_statement, pdf_bytes
from .test_views import upload_file

ROWS = [
    [(DATE, "Oct 1"), (DESCRIPTION, "Opening balance"), (BALANCE, "2,000.00")],
    [(DATE, "Oct 2"), (DESCRIPTION, "POS PURCHASE PIZZA NOVA #123"), (OUT, "45.67")],
    [(DESCRIPTION, "TORONTO ON")],
    [(DATE, "Oct 15"), (DESCRIPTION, "PAYROLL DEPOSIT ACME CORP"), (IN, "2,345.10")],
    [(DATE, "Oct 20"), (DESCRIPTION, "BILL PAYMENT ROGERS 5191000011112222"), (OUT, "80.00")],
    [(DESCRIPTION, "Closing balance"), (BALANCE, "4,219.43")],
    None,
    None,
    [(40, "Questions? Call 1-800-555-0100 or visit your branch.")],
]

# A credit card statement: a two-line header, transaction and posting dates, one amount column
# where purchases are positive and payments say CR.
CARD = [
    [(40, "CIBC Dividend Visa Card")],
    [(40, "Card number 4500 **** **** 1234"), (400, "Payment due date: January 21, 2027")],
    [(40, "Statement period: December 16, 2026 to January 15, 2027")],
    None,
    [(40, "Trans"), (90, "Post")],
    [(40, "date"), (90, "date"), (150, "Description"), (-500, "Amount ($)")],
    [(40, "Dec 28"), (90, "Dec 29"), (150, "PIZZA NOVA TORONTO ON"), (-500, "45.67")],
    [(40, "Jan 2"), (90, "Jan 3"), (150, "PAYMENT THANK YOU"), (-500, "500.00 CR")],
    [(40, "Jan 5"), (90, "Jan 6"), (150, "AMAZON.CA"), (-500, "1,299.00")],
    [(150, "Total"), (-500, "844.67")],
]


@pytest.fixture
def client_alice(client, alice):
    client.force_login(alice)
    return client


@pytest.fixture
def bank_pdf():
    return pdf_bytes(bank_statement(ROWS))


@pytest.fixture
def card_pdf():
    return pdf_bytes(CARD)


# --- Reading ---


def test_bank_statement_rows(bank_pdf):
    result = parsers.parse(bank_pdf)
    assert result.layout.name == "bmo_pdf"
    assert result.layout.bank == "BMO"
    assert [(row.date, row.amount) for row in result.rows] == [
        (date(2026, 10, 2), Decimal("-45.67")),
        (date(2026, 10, 15), Decimal("2345.10")),
        (date(2026, 10, 20), Decimal("-80.00")),
    ]
    # The wrapped description joins its line; opening and closing balances aren't transactions.
    assert result.rows[0].description == "POS PURCHASE PIZZA NOVA #123 TORONTO ON"
    assert result.skipped == 2


def test_everything_above_the_header_is_dropped(bank_pdf):
    text = str(pdf.read(bank_pdf).all_lines())
    for kept_out in ("Jane", "Example Street", "1234 5678-901", "M5V", "1-800"):
        assert kept_out not in text


def test_card_statement_flips_the_sign_for_a_debt_account(card_pdf):
    result = parsers.parse(card_pdf, debt=True)
    assert result.layout.name == "cibc_pdf"
    assert [row.amount for row in result.rows] == [
        Decimal("-45.67"),
        Decimal("500.00"),
        Decimal("-1299.00"),
    ]
    # The two-line header's transaction date, not the posting date, and the year from the
    # statement's latest date: December is last year's.
    assert [row.date for row in result.rows] == [
        date(2026, 12, 28),
        date(2027, 1, 2),
        date(2027, 1, 5),
    ]
    assert result.skipped == 1  # the total


def test_two_line_header_labels(card_pdf):
    assert pdf.read(card_pdf).labels == ["Trans date", "Post date", "Description", "Amount ($)"]


def test_single_amount_column_keeps_its_sign_for_other_accounts():
    statement = pdf_bytes(
        [
            [(40, "Wealthsimple")],
            [(40, "Date"), (120, "Transaction"), (220, "Description"), (-500, "Amount")],
            [(40, "2026-10-01"), (120, "SPEND"), (220, "Pizza Nova"), (-500, "-45.67")],
            [(40, "2026-10-03"), (120, "DEP"), (220, "Deposit"), (-500, "1,000.00")],
        ]
    )
    result = parsers.parse(statement)
    assert result.layout.name == "wealthsimple_pdf"
    assert [(r.description, r.amount) for r in result.rows] == [
        ("Pizza Nova", Decimal("-45.67")),
        ("Deposit", Decimal("1000.00")),
    ]


def test_header_on_every_page_and_a_page_without_one():
    page_two = bank_statement(
        [[(DATE, "Oct 22"), (DESCRIPTION, "LOBLAWS"), (OUT, "120.00")]],
        preamble=[[(40, "Account number 1234 5678-901"), (400, "Page 2 of 3")], None],
    )
    # No header: the last page's columns are reused, and its other lines aren't rows.
    page_three = [
        [(40, "Page 3 of 3")],
        [(DATE, "Oct 30"), (DESCRIPTION, "SHELL"), (OUT, "60.00")],
        [(40, "Thank you for banking with us")],
    ]
    result = parsers.parse(pdf_bytes(bank_statement(ROWS), page_two, page_three))
    assert [row.description for row in result.rows] == [
        "POS PURCHASE PIZZA NOVA #123 TORONTO ON",
        "PAYROLL DEPOSIT ACME CORP",
        "BILL PAYMENT ROGERS 5191000011112222",
        "LOBLAWS",
        "SHELL",
    ]


def test_bank_detection():
    def parser_of(first_line):
        statement = pdf_bytes(bank_statement(ROWS, preamble=[[(40, first_line)], None]))
        return pdf.read(statement).parser

    assert parser_of("BMO Bank of Montreal") == "bmo_pdf"
    assert parser_of("CIBC Smart Account") == "cibc_pdf"
    assert parser_of("Wealthsimple Cash") == "wealthsimple_pdf"
    assert parser_of("Example Credit Union") == "pdf_statement"


def test_every_pdf_parser_is_a_batch_parser_choice():
    assert set(pdf.PARSER_BANKS) <= set(Parser.values)
    assert parsers.bank_for("cibc_pdf") == "CIBC"
    assert parsers.bank_for("pdf_statement") == ""
    assert parsers.bank_for("bmo_bank") == "BMO"


@pytest.mark.parametrize(
    "text, expected",
    [
        ("45.67", "45.67"),
        ("1,234.56", "1234.56"),
        ("$1,234.56", "1234.56"),
        ("-12.00", "-12.00"),
        ("12.00-", "-12.00"),
        ("(12.00)", "-12.00"),
        ("500.00 CR", "-500.00"),
        ("500.00cr", "-500.00"),
        ("12", None),
        ("1.234", None),
        ("(12.00", None),
        ("1,23.00", None),
        ("Oct 2", None),
    ],
)
def test_parse_amount(text, expected):
    assert pdf.parse_amount(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Oct 2", date(2026, 10, 2)),
        ("OCT 02", date(2026, 10, 2)),
        ("Oct. 2", date(2026, 10, 2)),
        ("Sept 30", date(2026, 9, 30)),
        ("2 Oct", date(2026, 10, 2)),
        ("10/02", date(2026, 10, 2)),
        ("Dec 28", date(2025, 12, 28)),  # after the end date, so last year
        ("Feb 29", None),  # neither 2026 nor 2025 has one
        ("2026-09-30", date(2026, 9, 30)),
        ("October 2, 2026", date(2026, 10, 2)),
        ("Oct 32", None),
        ("Pizza", None),
        ("45.67", None),
    ],
)
def test_parse_date(text, expected):
    assert pdf.parse_date(text, date(2026, 10, 31)) == expected


def test_february_29_in_a_leap_year():
    assert pdf.parse_date("Feb 29", date(2028, 3, 15)) == date(2028, 2, 29)


def test_dates_without_a_year_need_an_end_date():
    assert pdf.parse_date("Oct 2", None) is None
    assert pdf.parse_date("2026-10-02", None) == date(2026, 10, 2)


def test_end_date_falls_back_to_today_and_ignores_far_future_dates():
    statement = pdf_bytes(
        bank_statement(ROWS, preamble=[[(40, "Card valid through December 31, 2099")], None])
    )
    assert pdf.read(statement, today=date(2026, 11, 5)).end == date(2026, 11, 5)


# --- Files that can't be read ---


def test_not_really_a_pdf():
    with pytest.raises(ValidationError, match="couldn't be read"):
        parsers.parse(b"%PDF-1.7\nnot a pdf at all")


def test_password_protected():
    with pytest.raises(ValidationError, match="password-protected"):
        parsers.parse(pdf_bytes(bank_statement(ROWS), password="secret"))


def test_no_text_in_it():
    with pytest.raises(ValidationError, match="no text"):
        parsers.parse(pdf_bytes([[]]))


def test_too_many_pages(monkeypatch, bank_pdf):
    monkeypatch.setattr(pdf, "MAX_PAGES", 1)
    with pytest.raises(ValidationError, match="more than 1 pages"):
        parsers.parse(pdf_bytes(bank_statement(ROWS), bank_statement(ROWS)))


def test_no_transactions():
    with pytest.raises(parsers.NoRows):
        parsers.parse(pdf_bytes(bank_statement([])))


# --- The mapping fallback ---

UNNAMED = [
    [(40, "Example Credit Union")],
    [(40, "Date"), (120, "Details"), (-400, "Value")],
    [(40, "Oct 3"), (120, "COFFEE"), (-400, "-4.50")],
    [(40, "Oct 4"), (120, "BOOKS"), (-400, "-30.00")],
]


def test_header_without_amount_column_names_goes_to_mapping():
    with pytest.raises(parsers.UnknownLayout) as raised:
        parsers.parse(pdf_bytes(UNNAMED))
    preview = raised.value.preview
    assert preview.has_header
    assert preview.names == ["Date", "Details", "Value"]
    assert preview.samples[0] == ["2026-10-03", "2026-10-04"]
    assert preview.guess()["date_format"] == "%Y-%m-%d"


def test_a_mapped_pdf_layout_is_saved_and_reused(alice, chequing):
    actor = Actor.for_user(alice)
    values = {
        "date_column": 0,
        "date_format": "%Y-%m-%d",
        "description_column": 1,
        "amount_style": "negative_out",
        "amount_column": 2,
    }
    batch = services.create_batch(actor, chequing, pdf_bytes(UNNAMED), mapping=values)
    assert batch.parser == "column_mapping"
    assert batch.row_count == 2
    # The next statement with the same header is read by the saved mapping.
    later = UNNAMED + [[(40, "Oct 9"), (120, "LUNCH"), (-400, "-12.00")]]
    again = services.create_batch(actor, chequing, pdf_bytes(later))
    assert again.mapping == batch.mapping
    assert ColumnMapping.objects.filter(user=alice).count() == 1
    assert again.row_count == 3


def test_no_header_keeps_only_lines_that_start_with_a_date():
    statement = pdf_bytes(
        [
            [(40, "Example Credit Union"), (300, "Member 123456")],
            [(40, "Oct 3"), (120, "COFFEE"), (-400, "-4.50")],
            [(40, "Oct 4"), (120, "BOOKS"), (-400, "-30.00")],
            [(40, "Thanks for being a member")],
        ]
    )
    table = pdf.read(statement)
    assert table.labels is None
    assert table.lines == [["2026-10-03", "COFFEE", "-4.50"], ["2026-10-04", "BOOKS", "-30.00"]]
    with pytest.raises(parsers.UnknownLayout) as raised:
        parsers.parse(statement)
    assert not raised.value.preview.has_header


# --- Through the pipeline ---


def test_create_batch_from_a_pdf(alice, chequing, bank_pdf):
    batch = services.create_batch(Actor.for_user(alice), chequing, bank_pdf)
    assert batch.parser == "bmo_pdf"
    assert batch.get_parser_display() == "BMO PDF statement"
    assert batch.bank == "BMO"
    assert (batch.row_count, batch.skipped_count) == (3, 2)
    descriptions = [row.raw_description for row in batch.rows.all()]
    # Identifiers are stripped like a CSV's.
    assert not any("5191000011112222" in text for text in descriptions)


def test_create_batch_uses_the_accounts_debt_for_the_sign(alice, mastercard, card_pdf):
    batch = services.create_batch(Actor.for_user(alice), mastercard, card_pdf)
    assert sorted(row.amount for row in batch.rows.all()) == [
        Decimal("-1299.00"),
        Decimal("-45.67"),
        Decimal("500.00"),
    ]


def test_upload_a_pdf(client_alice, chequing, bank_pdf):
    response = upload_file(client_alice, chequing, bank_pdf, name="statement.pdf")
    assert response.status_code == 200
    assert response.json()["layout"] == "BMO PDF statement"
    assert response.json()["rows"] == 3


def test_upload_an_unknown_pdf_asks_for_the_columns(client_alice, chequing):
    response = upload_file(client_alice, chequing, pdf_bytes(UNNAMED), name="statement.pdf")
    assert response.status_code == 400
    assert "Details" in response.json()["mapping_html"]


# --- Layouts seen in real statements (masked pdf_layout output), with fake values ---


def test_statement_without_space_characters():
    """BMO: no space characters (only gaps), a two-line header whose amount columns are
    "Amounts deducted from your account ($)" and "Amounts added to your account ($)", the
    account's name between the header and the rows, and "Closing totals" at the end."""
    statement = pdf_bytes(
        [
            [(62, "Everyday Banking statement")],
            [(62, "For the period ending October 31, 2026")],
            None,
            [(303, "Amounts deducted"), (402, "Amounts added")],
            [
                (62, "Date"),
                (102, "Description"),
                (-370, "from your account ($)"),
                (-458, "to your account ($)"),
                (-534, "Balance ($)"),
            ],
            [(102, "Primary Chequing Account #1234 5678-901")],
            [(62, "Sep 26"), (102, "Opening balance"), (-534, "2,000.00")],
            [(62, "Sep 27"), (102, "Debit Card Purchase, PIZZA NOVA"), (-370, "45.67")],
            [(102, "27SEP2026, TORONTO (CANADA) ON")],
            [(62, "Oct 1"), (102, "Payroll Deposit, ACME CORP/PAY"), (-458, "1,234.56")],
            [(62, "Oct 2"), (102, "Closing totals"), (-370, "45.67"), (-458, "1,234.56")],
        ],
        no_spaces=True,
    )
    table = pdf.read(statement)
    assert table.labels == [
        "Date",
        "Description",
        "Amounts deducted from your account ($)",
        "Amounts added to your account ($)",
        "Balance ($)",
    ]
    result = parsers.parse(statement)
    assert [(r.date, r.description, r.amount) for r in result.rows] == [
        (
            date(2026, 9, 27),
            "Debit Card Purchase, PIZZA NOVA 27SEP2026, TORONTO (CANADA) ON",
            Decimal("-45.67"),
        ),
        (date(2026, 10, 1), "Payroll Deposit, ACME CORP/PAY", Decimal("1234.56")),
    ]
    assert result.skipped == 2  # the opening balance and the closing totals


def test_dates_with_no_space_between_month_and_day():
    assert pdf.parse_date("Sep26", date(2026, 10, 31)) == date(2026, 9, 26)
    assert pdf.parse_date("Oct2", date(2026, 10, 31)) == date(2026, 10, 2)


def test_a_row_without_a_date_has_the_date_of_the_row_above():
    """CIBC prints each date once; the rows under it on the same day have none."""
    statement = pdf_bytes(
        bank_statement(
            [
                [(DATE, "Sep 1"), (DESCRIPTION, "Opening balance"), (BALANCE, "$2,000.00")],
                [(DATE, "Sep 15"), (DESCRIPTION, "SERVICE CHARGE"), (OUT, "16.95")],
                [(DESCRIPTION, "SERVICE CHARGE REBATE"), (IN, "16.95")],
                [(DESCRIPTION, "Closing balance"), (BALANCE, "$2,000.00")],
            ],
            preamble=[[(40, "CIBC Account Statement Sep 1 to Sep 30, 2026")], None],
        )
    )
    result = parsers.parse(statement)
    assert [(r.date, r.amount) for r in result.rows] == [
        (date(2026, 9, 15), Decimal("-16.95")),
        (date(2026, 9, 15), Decimal("16.95")),
    ]


@pytest.mark.parametrize("minus", ["\u2013", "\u2212", "\u2014", "-"])
def test_minus_signs_other_than_a_hyphen(minus):
    assert pdf.parse_amount(f"{minus}$12.34") == "-12.34"


def test_wealthsimple_activity_with_en_dash_amounts():
    """Wealthsimple: DATE, POSTED DATE, DESCRIPTION, AMOUNT (CAD), BALANCE (CAD), ISO dates,
    money out written "–$9.99"."""
    statement = pdf_bytes(
        [
            [(307, "Chequing account statement")],
            [(24, "Wealthsimple"), (357, "Sep 1 - Sep 30, 2026")],
            [(24, "Activity")],
            None,
            [
                (25, "DATE"),
                (86, "POSTED DATE"),
                (146, "DESCRIPTION"),
                (-371, "AMOUNT (CAD)"),
                (-434, "BALANCE (CAD)"),
            ],
            [
                (24, "2026-09-01"),
                (85, "2026-09-02"),
                (146, "Interest earned"),
                (-372, "$1.23"),
                (-435, "$500.00"),
            ],
            [
                (24, "2026-09-03"),
                (85, "2026-09-03"),
                (146, "Pizza Nova"),
                (-372, "\u2013$45.67"),
                (-435, "$454.33"),
            ],
        ],
        font_size=6,
    )
    result = parsers.parse(statement)
    assert result.layout.name == "wealthsimple_pdf"
    assert [(r.description, r.amount) for r in result.rows] == [
        ("Interest earned", Decimal("1.23")),
        ("Pizza Nova", Decimal("-45.67")),
    ]


# --- pdf_layout ---


def test_pdf_layout_masks_everything_but_table_words(tmp_path, bank_pdf):
    path = tmp_path / "statement.pdf"
    path.write_bytes(bank_pdf)
    out = io.StringIO()
    call_command("pdf_layout", str(path), stdout=out)
    output = out.getvalue()
    for secret in ("Jane", "Example", "PIZZA", "ROGERS", "45.67", "2,345.10", "1234", "M5V"):
        assert secret not in output
    assert "5191000011112222" not in output and "0100" not in output
    assert "Withdrawals ($)" in output and "Opening balance" in output
    assert "Bank: BMO (bmo_pdf)." in output
    assert "money out column 2, in 3 (debit_credit)" in output
    assert "date | text(7 words) | amount | - | -" in output


def test_pdf_layout_refuses_other_files(tmp_path):
    path = tmp_path / "statement.csv"
    path.write_bytes(b"Date,Amount\n")
    with pytest.raises(CommandError, match="isn't a PDF"):
        call_command("pdf_layout", str(path))
    with pytest.raises(CommandError, match="Can't read"):
        call_command("pdf_layout", str(tmp_path / "missing.pdf"))


def test_pdf_layout_masks_words_that_are_also_names(tmp_path):
    statement = pdf_bytes(
        bank_statement(
            [[(DATE, "Sep 26"), (DESCRIPTION, "E-TRANSFER FROM JUNE PRICE"), (IN, "50.00")]],
            preamble=[[(40, "May Cash Price"), (300, "Statement period ending Sep 30, 2026")]],
        )
    )
    path = tmp_path / "statement.pdf"
    path.write_bytes(statement)
    out = io.StringIO()
    call_command("pdf_layout", str(path), stdout=out)
    output = out.getvalue()
    for name in ("Price", "PRICE", "Cash", "May", "JUNE"):
        assert name not in output
    # A month just before a day is kept, to show how dates are written.
    assert "Sep 99" in output


def test_pdf_layout_writes_utf8_to_a_file(tmp_path, bank_pdf):
    path, output = tmp_path / "statement.pdf", tmp_path / "layout.txt"
    path.write_bytes(bank_pdf)
    out = io.StringIO()
    call_command("pdf_layout", str(path), "--output", str(output), stdout=out)
    assert "written to" in out.getvalue()
    text = output.read_text(encoding="utf-8")
    assert "Bank: BMO (bmo_pdf)." in text and "PIZZA" not in text
