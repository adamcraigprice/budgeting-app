"""Qtrade activity exports (the HTML-table `.xls`): the HTML reader, the parser and type map,
the upload into a review, confirm into the investment ledger and the derived holdings,
duplicates and undo. Every file here is fake data in the layout taken from wealth-sleuth's
parser."""

from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.banking import services as banking
from apps.banking.models import (
    HoldingSnapshot,
    HoldingSource,
    InvestmentTransaction,
    Security,
    SecurityType,
)
from apps.core.audit import Actor
from apps.imports import activity, services
from apps.imports.models import BatchKind, BatchStatus, ImportBatch, PendingInvestmentRow
from apps.imports.parsers import activity as parser
from apps.transactions.models import Transaction

COLUMNS = (
    "Entry Date",
    "Settlement Date",
    "Action",
    "Symbol",
    "Description",
    "Qty",
    "Price",
    "Comm.",
    "Net Amount",
)


def table(*rows, header=COLUMNS, before=""):
    """An HTML-table `.xls` like Qtrade's, with `rows` as tuples of cells."""

    def tr(cells, tag="td"):
        return "<tr>" + "".join(f"<{tag}>{cell}</{tag}>" for cell in cells) + "</tr>"

    body = "\n".join([tr(header, "th"), *(tr(row) for row in rows)])
    return f"<html><body>{before}<table>\n{body}\n</table></body></html>".encode()


def row(day="01-Oct-26", action="BUY", symbol="XEQT", qty="1", price="30", comm="0", net="-30"):
    return (day, day, action, symbol, "ISHARES CORE EQUITY ETF PORTFOLIO", qty, price, comm, net)


def parse(data):
    return parser.parse(data, 3000)


@pytest.fixture
def tfsa(alice):
    return banking.create_account(Actor.for_user(alice), name="TFSA", type="tfsa")


@pytest.fixture
def margin(alice):
    return banking.create_account(Actor.for_user(alice), name="Margin", type="non_registered")


@pytest.fixture
def client_alice(client, alice):
    client.force_login(alice)
    return client


def upload(account, data, group=None):
    return services.create_batch(Actor.for_user(account.user), account, data, group=group)


# HTML reader


def test_html_rows_reads_cells():
    data = (
        b"<html><head><title>Ignored</title><style>td {}</style></head><body><table>"
        b"<tr><th>A</th><th colspan='2'>B</th></tr>"
        b"<tr><td> one\n two </td><td><b>S&amp;P</b><br>500</td><td>&nbsp;</td>"
        b"<tr><td>implicit close"
        b"</table></body></html>"
    )
    assert list(parser.html_rows(data)) == [
        ["A", "B", ""],
        ["one two", "S&P 500", ""],
        ["implicit close"],
    ]


def test_html_rows_across_chunks():
    data = table(*[row() for _ in range(50)])
    rows = list(parser.html_rows(data, chunk=7))
    assert len(rows) == 51
    assert rows[0] == list(COLUMNS)


@pytest.mark.parametrize(
    "prefix", [b"", b"\xef\xbb\xbf", b"  \r\n\t", b"\xef\xbb\xbf\n <!DOCTYPE html>"]
)
def test_is_html_sniffs_markup_after_whitespace_or_a_bom(prefix):
    assert parser.is_html(prefix + b"<html><table></table></html>")


def test_utf16_html_is_read():
    data = table(row()).decode().encode("utf-16")
    assert parser.is_html(data)
    (parsed,) = parse(data).rows
    assert parsed.symbol == "XEQT"


def test_csv_is_not_html(bmo_bank_csv, wealthsimple_activity_csv):
    assert not parser.is_html(bmo_bank_csv)
    assert not parser.is_html(wealthsimple_activity_csv)


# Parser


def test_parses_the_fixture(qtrade_activity_xls):
    result = parse(qtrade_activity_xls)
    assert result.layout.name == "qtrade_activity"
    assert result.layout.bank == "Qtrade"
    # The title rows come before the header; the blank row is ignored; the "Total" and
    # "As of ..." footers can't be dated, so they're skipped.
    assert result.skipped == 2
    kinds = [(r.type, r.subtype) for r in result.rows]
    assert kinds == [
        ("cash", "deposit"),
        ("buy", "buy"),
        ("buy", "buy"),
        ("buy", "buy"),
        ("cash", "dividend"),
        ("cash", "dividend"),
        ("cash", "dividend"),
        ("fee", "tax"),
        ("fee", "tax"),
        ("sell", "sell"),
        ("cash", "other"),
    ]


def test_row_fields(qtrade_activity_xls):
    rows = parse(qtrade_activity_xls).rows
    buy = rows[1]
    assert buy.date == date(2026, 9, 3)
    assert buy.settlement_date == date(2026, 9, 4)
    assert buy.symbol == "XEQT"
    # A <br> inside a cell is a space.
    assert buy.name == "ISHARES CORE EQUITY ETF PORTFOLIO COMMON"
    assert buy.quantity == Decimal("10")
    assert buy.price == Decimal("30.50")
    assert buy.fees == Decimal("8.75")
    assert buy.amount == Decimal("-313.75")
    # Entities are decoded and markup inside a cell dropped; parentheses are negative.
    assert rows[2].name == "VANGUARD S&P 500 INDEX ETF"
    assert rows[2].amount == Decimal("-200.00")
    # Qtrade's file has no currency column: every row is CAD (wealth-sleuth's assumption),
    # even a US dividend.
    assert {r.currency for r in rows} == {"CAD"}
    # A cash movement's quantity is its size; a cash row has no symbol or security name.
    deposit = rows[0]
    assert (deposit.quantity, deposit.amount) == (Decimal("1000.00"), Decimal("1000.00"))
    assert (deposit.symbol, deposit.name) == ("", "")
    assert rows[-1].symbol == ""


def test_type_map():
    actions = {
        "BUY": ("buy", "buy"),
        "Sell": ("sell", "sell"),
        "CASH RECEIPT": ("cash", "deposit"),
        "US CASH DIVIDEND": ("cash", "dividend"),
        "CDN CASH DIVIDEND": ("cash", "dividend"),
        "DIVIDEND": ("cash", "dividend"),
        "IRS WHT(TREATY)- POOL 2": ("fee", "tax"),
        " irs   wht ": ("fee", "tax"),
        "TRANSFER": ("cash", "other"),
        "": ("cash", "other"),
    }
    assert {action: parser.QTRADE_ACTIVITY.kind(action) for action in actions} == actions


def test_sells_are_negative_and_buys_positive_whatever_the_file_says():
    rows = parse(
        table(
            row(action="SELL", qty="3", price="31", net="93"),
            row(action="BUY", qty="-3", price="31", net="-93"),
        )
    ).rows
    assert [r.quantity for r in rows] == [Decimal("-3"), Decimal("3")]


def test_a_currency_column_is_used_when_the_file_has_one():
    rows = parse(
        table(
            (*row(symbol="AAPL"), "usd"),
            (*row(), ""),
            header=(*COLUMNS, "Currency"),
        )
    ).rows
    assert [r.currency for r in rows] == ["USD", "CAD"]


def test_garbage_footer_rows_are_skipped():
    result = parse(
        table(
            row(),
            ("Total", "", "", "", "", "", "", "", "-30.00"),
            ("Generated 2026-10-31 at 22:21",) + ("",) * 8,
            ("", "", "", "", "", "", "", "", ""),
            ("01-Oct-26", "", "BUY", "XEQT", "x", "1", "30", "0", "not a number"),
        )
    )
    assert len(result.rows) == 1
    assert result.skipped == 3


def test_iso_dates_and_columns_in_any_order():
    header = ("Net Amount", "Action", "Entry Date", "Symbol", "Description", "Qty", "Price")
    data = table(
        ("1,500.00", "CASH RECEIPT", "2026-10-01", "", "Deposit", "", ""),
        header=(*header, "Comm.", "Settlement Date", "Account"),
    )
    (parsed,) = parse(data).rows
    assert (parsed.date, parsed.amount, parsed.subtype) == (
        date(2026, 10, 1),
        Decimal("1500.00"),
        "deposit",
    )
    assert parsed.settlement_date is None


def test_header_after_title_rows():
    data = table(row(), before="<table><tr><td>Account Activity</td></tr></table>")
    assert len(parse(data).rows) == 1


def test_other_html_is_refused_not_read_as_a_statement():
    with pytest.raises(ValidationError, match="isn't an activity export"):
        parse(b"<html><body><table><tr><td>Date</td><td>Amount</td></tr></table></body></html>")


def test_a_legacy_binary_xls_is_refused():
    with pytest.raises(ValidationError, match="older binary Excel"):
        parse(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 512)


def test_qtrade_file_with_no_rows():
    with pytest.raises(ValidationError, match="no activity rows"):
        parse(table(("As of 2026-10-31",) + ("",) * 8))


def test_other_layouts_are_not_qtrade(wealthsimple_activity_csv, wealthsimple_investment_csv):
    assert parse(wealthsimple_activity_csv).layout.name == "wealthsimple_activity"
    assert parse(wealthsimple_investment_csv) is None
    assert parser.QTRADE_ACTIVITY.columns(list(parser.WEALTHSIMPLE_ACTIVITY.required)) is None
    assert parser.WEALTHSIMPLE_ACTIVITY.columns(list(COLUMNS)) is None


def test_too_many_rows():
    with pytest.raises(ValidationError, match="more than 3 activity rows"):
        parser.parse(table(*[row()] * 4), 3)


# Upload


def test_upload_stages_an_activity_batch(tfsa, qtrade_activity_xls):
    batch = upload(tfsa, qtrade_activity_xls)
    assert batch.kind == BatchKind.INVESTMENT_ACTIVITY
    assert batch.parser == "qtrade_activity"
    assert batch.bank == "Qtrade"
    assert (batch.row_count, batch.skipped_count) == (11, 2)
    assert (batch.first_date, batch.last_date) == (date(2026, 9, 2), date(2026, 10, 14))
    rows = list(batch.investment_rows.all())
    assert len(rows) == 11
    assert not batch.rows.exists()
    # The fake card number in the deposit's description is stripped before anything is saved.
    assert "4520123456789012" not in rows[0].description
    assert rows[0].is_contribution


def test_non_registered_rows_are_not_contributions(margin, qtrade_activity_xls):
    batch = upload(margin, qtrade_activity_xls)
    assert not batch.investment_rows.filter(is_contribution=True).exists()


def test_qtrade_needs_an_investment_account(chequing, qtrade_activity_xls):
    with pytest.raises(ValidationError, match="investment account"):
        upload(chequing, qtrade_activity_xls)
    assert not ImportBatch.objects.exists()


def test_legacy_xls_upload_is_refused(tfsa):
    with pytest.raises(ValidationError, match="older binary Excel"):
        upload(tfsa, b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 512)
    assert not ImportBatch.objects.exists()


def test_other_html_upload_is_refused(tfsa):
    with pytest.raises(ValidationError, match="isn't an activity export"):
        upload(tfsa, b"<html><body><p>Not a table</p></body></html>")
    assert not ImportBatch.objects.exists()


# Confirm


def test_confirm_saves_the_ledger(alice, tfsa, qtrade_activity_xls):
    batch = upload(tfsa, qtrade_activity_xls)
    (confirmed,) = services.confirm_group(Actor.for_user(alice), batch.group)
    assert confirmed.status == BatchStatus.COMMITTED
    assert confirmed.committed_count == 11
    saved = InvestmentTransaction.objects.filter(account=tfsa)
    assert saved.count() == 11
    assert all(r.import_batch_id == batch.pk for r in saved)
    assert not Transaction.objects.exists()
    assert not PendingInvestmentRow.objects.exists()
    securities = {s.ticker: s for s in Security.objects.filter(user=alice).exclude(ticker="")}
    assert set(securities) == {"XEQT", "VFV", "AAPL"}
    assert securities["VFV"].type == SecurityType.ETF
    assert securities["AAPL"].type == SecurityType.EQUITY
    sell = saved.get(type="sell")
    assert (sell.security, sell.quantity) == (securities["XEQT"], Decimal("-2"))


def test_confirm_derives_holdings(alice, tfsa, qtrade_activity_xls):
    batch = upload(tfsa, qtrade_activity_xls)
    services.confirm_group(Actor.for_user(alice), batch.group)
    rows = {
        r.security.ticker or r.security.name: r
        for r in HoldingSnapshot.objects.filter(account=tfsa).select_related("security")
    }
    assert {r.date for r in rows.values()} == {date(2026, 10, 14)}
    assert {r.source for r in rows.values()} == {HoldingSource.DERIVED}
    # XEQT: 10 bought for 313.75 (commission included), 2 sold at average cost: 8 shares,
    # cost 251.00, valued at the last trade price 31.00. Dividend rows' quantities don't count.
    xeqt = rows["XEQT"]
    assert (xeqt.quantity, xeqt.price, xeqt.value, xeqt.book_cost) == (
        Decimal("8"),
        Decimal("31"),
        Decimal("248.00"),
        Decimal("251.00"),
    )
    assert (rows["VFV"].value, rows["VFV"].book_cost) == (Decimal("200.00"), Decimal("200.00"))
    assert (rows["AAPL"].value, rows["AAPL"].currency) == (Decimal("250.00"), "CAD")
    # Cash is the sum of the net amounts: the file's own "Total" footer.
    assert rows["Cash (CAD)"].value == Decimal("305.27")
    assert set(rows) == {"XEQT", "VFV", "AAPL", "Cash (CAD)"}


def test_reimporting_flags_and_skips_duplicates(alice, tfsa, qtrade_activity_xls):
    first = upload(tfsa, qtrade_activity_xls)
    services.confirm_group(Actor.for_user(alice), first.group)
    again = upload(tfsa, qtrade_activity_xls)
    assert again.investment_rows.filter(is_duplicate=True).count() == 11
    assert list(again.earlier_imports_of_same_file()) == [first]
    services.confirm_group(Actor.for_user(alice), again.group)
    again.refresh_from_db()
    assert again.committed_count == 0
    assert InvestmentTransaction.objects.count() == 11


def test_the_same_rows_from_another_brokerage_are_not_duplicates(alice, tfsa):
    """Fingerprints include the brokerage, so a Qtrade row never matches a Wealthsimple one."""
    first = upload(tfsa, table(row()))
    services.confirm_group(Actor.for_user(alice), first.group)
    key = InvestmentTransaction.objects.get().plaid_investment_transaction_id
    (parsed,) = parse(table(row())).rows
    assert activity.fingerprint("qtrade", parsed) == key
    assert activity.fingerprint("wealthsimple", parsed) != key


def test_undo_removes_the_ledger_and_derived_holdings(alice, tfsa, qtrade_activity_xls):
    batch = upload(tfsa, qtrade_activity_xls)
    services.confirm_group(Actor.for_user(alice), batch.group)
    services.undo_batch(Actor.for_user(alice), batch)
    batch.refresh_from_db()
    assert batch.status == BatchStatus.UNDONE
    assert not InvestmentTransaction.objects.exists()
    assert not HoldingSnapshot.objects.filter(account=tfsa).exists()
    again = upload(tfsa, qtrade_activity_xls)
    assert not again.investment_rows.filter(is_duplicate=True).exists()


# Pages


def review_data(batch):
    return {f"activity_{r.pk}": "on" for r in batch.investment_rows.all() if not r.is_duplicate}


def test_upload_page_reviews_qtrade(client_alice, tfsa, qtrade_activity_xls):
    response = client_alice.post(
        reverse("import_upload"),
        {
            "account": tfsa.pk,
            "file": SimpleUploadedFile(
                "activity.xls", qtrade_activity_xls, "application/vnd.ms-excel"
            ),
        },
    )
    batch = ImportBatch.objects.get()
    assert response.status_code == 302
    page = client_alice.get(batch.group.get_absolute_url())
    assert page.status_code == 200
    content = page.content.decode()
    assert "Qtrade activity export into TFSA" in content
    assert "11 activity rows found" in content
    assert "VANGUARD S&amp;P 500 INDEX ETF" in content
    assert "Contribution" in content
    assert "4520123456789012" not in content


def test_upload_page_accepts_xls(client_alice, tfsa):
    content = client_alice.get(reverse("import_upload")).content.decode()
    assert ".xls" in content


def test_review_page_confirms_ticked_rows(client_alice, tfsa, qtrade_activity_xls):
    batch = upload(tfsa, qtrade_activity_xls)
    data = review_data(batch)
    data.pop(next(iter(data)))
    response = client_alice.post(batch.group.get_absolute_url(), data)
    assert response.status_code == 302
    batch.refresh_from_db()
    assert (batch.status, batch.committed_count) == (BatchStatus.COMMITTED, 10)
    detail = client_alice.get(batch.get_absolute_url())
    assert "10 investment transactions imported" in detail.content.decode()


def test_another_users_qtrade_review_is_not_found(client, bob, tfsa, qtrade_activity_xls):
    batch = upload(tfsa, qtrade_activity_xls)
    client.force_login(bob)
    assert client.get(batch.group.get_absolute_url()).status_code == 404
    assert client.post(batch.group.get_absolute_url(), review_data(batch)).status_code == 404
    batch.refresh_from_db()
    assert batch.status == BatchStatus.PARSED
