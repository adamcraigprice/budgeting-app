"""OFX files (Quicken, QuickBooks and Microsoft Money downloads). Fake data."""

from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError

from apps.imports import parsers
from apps.imports.parsers import ofx

from .conftest import fixture_bytes


def test_a_quicken_card_download():
    result = parsers.parse(fixture_bytes("cibc_visa.qfx"))
    assert result.layout.name == "ofx" and result.skipped == 1
    assert [(row.date, row.amount, row.description, row.currency) for row in result.rows] == [
        # The memo starts with the name, so it says everything.
        (date(2026, 10, 1), Decimal("-45.67"), "PIZZA NOVA 1234 TORONTO ON", "CAD"),
        (date(2026, 10, 3), Decimal("-1299.00"), "BEST BUY #987 TORONTO, ON & ONLINE", "CAD"),
        (date(2026, 10, 5), Decimal("500.00"), "PAYMENT THANK YOU", "CAD"),
    ]
    details = result.details
    assert (details.bank, details.account_type, details.currency) == ("CIBC", "credit_card", "CAD")
    # The number is cut to its last 4 digits, and the balance is the ledger's, as an amount owed.
    assert details.last4 == "1234"
    assert (details.balance, details.balance_date) == (Decimal("844.67"), date(2026, 10, 15))
    assert "4500123412341234" not in repr(result)


def test_an_xml_bank_download():
    result = parsers.parse(fixture_bytes("chequing.ofx"))
    assert [(row.amount, row.description) for row in result.rows] == [
        (Decimal("1200.00"), "Payroll ACME CORP"),
        (Decimal("-64.20"), "Loblaws"),
    ]
    details = result.details
    assert (details.bank, details.account_type, details.last4) == ("Tangerine", "savings", "5678")
    assert (details.balance, details.balance_date) == (Decimal("3345.80"), date(2026, 10, 31))


def test_an_overdrawn_bank_account_keeps_its_sign():
    data = fixture_bytes("chequing.ofx").replace(b"3345.80", b"-12.00")
    assert parsers.parse(data).details.balance == Decimal("-12.00")


def test_a_file_for_two_accounts_is_refused():
    text = fixture_bytes("chequing.ofx").decode()
    section = text[text.index("<BANKMSGSRSV1>") : text.index("</OFX>")]
    with pytest.raises(ValidationError, match="covers 2 accounts"):
        parsers.parse(text.replace("</OFX>", section + "</OFX>").encode())


def test_a_file_with_no_statement_or_no_transactions():
    with pytest.raises(ValidationError, match="no account statement"):
        parsers.parse(b"OFXHEADER:100\r\n\r\n<OFX><SIGNONMSGSRSV1></SIGNONMSGSRSV1></OFX>")
    text = fixture_bytes("chequing.ofx").decode()
    start, end = text.index("<STMTTRN>"), text.rindex("</STMTTRN>") + len("</STMTTRN>")
    with pytest.raises(parsers.NoRows):
        parsers.parse((text[:start] + text[end:]).encode())


def test_too_many_rows(monkeypatch):
    monkeypatch.setattr(parsers, "MAX_ROWS", 1)
    with pytest.raises(ValidationError, match="more than 1 transactions"):
        parsers.parse(fixture_bytes("chequing.ofx"))


def test_xml_entities_are_never_expanded():
    """The tag scanner isn't an XML parser: a declared entity stays the text it is."""
    data = (
        fixture_bytes("chequing.ofx")
        .replace(b"<OFX>", b'<!DOCTYPE x [<!ENTITY a "boom">]><OFX>', 1)
        .replace(b"<NAME>Loblaws</NAME>", b"<NAME>&a; Loblaws</NAME>")
    )
    assert parsers.parse(data).rows[1].description == "&a; Loblaws"


def test_only_ofx_files_are_ofx():
    assert ofx.is_ofx(fixture_bytes("cibc_visa.qfx")) and ofx.is_ofx(fixture_bytes("chequing.ofx"))
    assert not ofx.is_ofx(fixture_bytes("bmo_bank.csv"))
