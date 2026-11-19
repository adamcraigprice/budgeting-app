"""Disnat activity exports (an Excel `.xlsx` workbook): the in-memory Excel reader, the parser
and type map with Disnat's quirks (a currency per row, quantities ignored on non-trade rows,
undated rows dated by settlement, name and account-ID cleanup), the upload into a review,
confirm into the investment ledger and the derived holdings, duplicates and undo. Every file
here is fake data in the layout taken from wealth-sleuth's parser."""

import io
import zipfile
from datetime import date, datetime
from decimal import Decimal

import openpyxl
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
    "Trade Date",
    "Settlement Date",
    "Transaction Type",
    "Symbol",
    "Description",
    "Quantity",
    "Price",
    "Price Currency",
    "Account Currency",
    "Commission Paid",
    "Settlement Amount",
)
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def workbook(*rows, header=COLUMNS, before=()):
    """An `.xlsx` like Disnat's, built in memory, with `rows` as tuples of cell values."""
    book = openpyxl.Workbook()
    sheet = book.active
    for line in (*before, header, *rows):
        sheet.append(list(line))
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def row(
    day=datetime(2026, 10, 1),
    kind="BUY",
    symbol="XEQT",
    qty=1,
    price=30,
    price_currency="CAD",
    account_currency="CAD",
    comm=0,
    net=-30,
    settle=None,
    description="ISHARES CORE EQUITY ETF PORTFOLIO",
):
    settle = day if settle is None else settle
    return (
        day,
        settle,
        kind,
        symbol,
        description,
        qty,
        price,
        price_currency,
        account_currency,
        comm,
        net,
    )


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


# Excel reader


def test_xlsx_rows_reads_cells_as_text():
    data = workbook(
        (datetime(2026, 10, 1), datetime(2026, 10, 1, 9, 30), date(2026, 10, 2), None),
        (30.25, 0.1, 1e-05, 20),
        ("  two\n words ", True, "", "-"),
        header=("A", "B", "C", "D"),
    )
    assert list(parser.xlsx_rows(data)) == [
        ["A", "B", "C", "D"],
        ["2026-10-01", "2026-10-01 09:30:00", "2026-10-02", ""],
        # Numbers in their shortest exact form, never through float arithmetic.
        ["30.25", "0.1", "0.00001", "20"],
        ["two words", "TRUE", "", "-"],
    ]


def test_xlsx_is_opened_read_only_from_memory(monkeypatch, disnat_activity_xlsx):
    calls = []
    load = openpyxl.load_workbook

    def spy(source, **kwargs):
        calls.append((source, kwargs))
        return load(source, **kwargs)

    monkeypatch.setattr(parser.openpyxl, "load_workbook", spy)
    assert parse(disnat_activity_xlsx).layout.name == "disnat_activity"
    ((source, kwargs),) = calls
    assert isinstance(source, io.BytesIO)
    assert kwargs == {"read_only": True, "data_only": True}


def test_the_active_sheet_is_read():
    book = openpyxl.Workbook()
    book.active.append(["Not this sheet"])
    sheet = book.create_sheet("Activity")
    sheet.append(list(COLUMNS))
    sheet.append(list(row()))
    book.active = 1
    buffer = io.BytesIO()
    book.save(buffer)
    (parsed,) = parse(buffer.getvalue()).rows
    assert parsed.symbol == "XEQT"


def test_is_xlsx_sniffs_a_zip(disnat_activity_xlsx, bmo_bank_csv, qtrade_activity_xls):
    assert parser.is_xlsx(disnat_activity_xlsx)
    assert not parser.is_xlsx(bmo_bank_csv)
    assert not parser.is_xlsx(qtrade_activity_xls)
    assert not parser.is_html(disnat_activity_xlsx)


def test_a_damaged_workbook_is_refused():
    with pytest.raises(ValidationError, match="can't be read"):
        parse(b"PK\x03\x04" + b"\x00" * 200)


def test_a_zip_that_isnt_a_workbook_is_refused():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("notes.txt", "hello")
    with pytest.raises(ValidationError, match="can't be read"):
        parse(buffer.getvalue())


def test_a_workbook_too_large_once_unpacked_is_refused(monkeypatch, disnat_activity_xlsx):
    monkeypatch.setattr(parser, "MAX_XLSX_UNPACKED_BYTES", 1000)
    with pytest.raises(ValidationError, match="too large once unpacked"):
        parse(disnat_activity_xlsx)


def crafted(header, last_row=1048576, dimension="A1:XFD1048576"):
    """A tiny workbook whose <dimension> tag claims a million rows of 16,384 columns, with
    `header` in row 1 and one cell in `last_row` (openpyxl pads to the claimed size)."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006"
    cells = "".join(
        f'<c r="{chr(65 + i)}1" t="inlineStr"><is><t>{name}</t></is></c>'
        for i, name in enumerate(header)
    )
    sheet = (
        f'<worksheet xmlns="{ns}"><dimension ref="{dimension}"/><sheetData>'
        f'<row r="1">{cells}</row><row r="{last_row}"><c r="A{last_row}" t="inlineStr">'
        "<is><t>x</t></is></c></row></sheetData></worksheet>"
    )
    sheet_type = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    parts = {
        "[Content_Types].xml": (
            f'<Types xmlns="{pkg}/content-types"><Default Extension="rels" '
            f'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{sheet_type}.sheet.main+xml"/>'
            f'<Override PartName="/xl/worksheets/sheet1.xml" '
            f'ContentType="{sheet_type}.worksheet+xml"/></Types>'
        ),
        "_rels/.rels": (
            f'<Relationships xmlns="{pkg}/relationships"><Relationship Id="rId1" '
            f'Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>'
        ),
        "xl/workbook.xml": (
            f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>'
            '<sheet name="S" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": (
            f'<Relationships xmlns="{pkg}/relationships"><Relationship Id="rId1" '
            f'Type="{rel}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
        ),
        "xl/worksheets/sheet1.xml": sheet,
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in parts.items():
            archive.writestr(name, text)
    return out.getvalue()


def test_a_sheet_claiming_a_million_rows_is_refused_quickly():
    # The review's crafted file: about 1.5 KB, but openpyxl would pad out a million rows.
    import time

    data = crafted(COLUMNS)
    assert len(data) < 3000
    started = time.monotonic()
    with pytest.raises(ValidationError, match="more than 10,000 rows"):
        parse(data)
    assert time.monotonic() - started < 5


def test_blank_rows_end_the_header_search():
    started = __import__("time").monotonic()
    with pytest.raises(ValidationError, match="Excel file isn't an activity export"):
        parse(crafted(("Nothing", "Here"), last_row=5000, dimension="A1:XFD5000"))
    assert __import__("time").monotonic() - started < 5


def test_other_workbooks_are_refused_not_read_as_a_statement():
    with pytest.raises(ValidationError, match="Excel file isn't an activity export"):
        parse(workbook(("2026-10-01", "12.00"), header=("Date", "Amount")))


def test_a_legacy_binary_xls_is_refused_for_disnat_too():
    with pytest.raises(ValidationError, match=r"older binary Excel.*\.xlsx.*Disnat"):
        parse(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 512)


# Parser


def test_parses_the_fixture(disnat_activity_xlsx):
    result = parse(disnat_activity_xlsx)
    assert result.layout.name == "disnat_activity"
    assert result.layout.bank == "Disnat"
    # The title rows come before the header; the blank row is ignored; the "Total" and
    # "As of ..." footers can't be dated, so they're skipped.
    assert result.skipped == 2
    kinds = [(r.type, r.subtype) for r in result.rows]
    assert kinds == [
        ("cash", "deposit"),
        ("cash", "deposit"),
        ("buy", "buy"),
        ("buy", "buy"),
        ("buy", "buy"),
        ("transfer", "transfer"),
        ("cash", "dividend"),
        ("cash", "dividend"),
        ("cash", "dividend"),
        ("fee", "tax"),
        ("sell", "sell"),
        ("transfer", "transfer"),
        ("transfer", "transfer"),
        ("cash", "other"),
    ]


def test_row_fields(disnat_activity_xlsx):
    rows = parse(disnat_activity_xlsx).rows
    buy = rows[2]
    assert (buy.date, buy.settlement_date) == (date(2026, 9, 4), date(2026, 9, 8))
    assert (buy.symbol, buy.name) == ("XEQT", "ISHARES CORE EQUITY ETF PORTFOLIO")
    assert (buy.quantity, buy.price, buy.fees, buy.amount) == (
        Decimal("20"),
        Decimal("30.25"),
        Decimal("5"),
        Decimal("-610"),
    )
    # Disnat's currency suffixes stay on the row; securities match without them.
    assert rows[3].symbol == "VFV-C"
    # Text dates and a negative sell quantity in the file.
    sell = rows[10]
    assert (sell.date, sell.settlement_date) == (date(2026, 10, 14), date(2026, 10, 15))
    assert (sell.quantity, sell.amount) == (Decimal("-5"), Decimal("150"))


def test_a_currency_per_row(disnat_activity_xlsx):
    rows = parse(disnat_activity_xlsx).rows
    # A USD price in a CAD account is a USD row; with no price currency ("-"), the account
    # currency is used.
    assert [r.currency for r in rows] == [
        "CAD",
        "USD",
        "CAD",
        "CAD",
        "USD",
        "CAD",
        "CAD",
        "CAD",
        "USD",
        "USD",
        "CAD",
        "CAD",
        "CAD",
        "CAD",
    ]


@pytest.mark.parametrize(
    ("price_currency", "account_currency", "expected"),
    [("usd", "CAD", "USD"), ("-", "usd", "USD"), ("", "", "CAD"), ("-", "-", "CAD")],
)
def test_currency_fallbacks(price_currency, account_currency, expected):
    (parsed,) = parse(
        workbook(row(price_currency=price_currency, account_currency=account_currency))
    ).rows
    assert parsed.currency == expected


def test_quantity_is_ignored_on_non_trade_rows(disnat_activity_xlsx):
    rows = parse(disnat_activity_xlsx).rows
    # Dividends, withholding tax and a cancellation repeat the position size in the file.
    assert [r.quantity for r in rows[6:10]] == [Decimal(0)] * 4
    assert rows[-1].quantity == Decimal(0)
    # A cash movement's quantity is its size (wealth-sleuth's rule).
    assert (rows[0].quantity, rows[0].amount) == (Decimal("2000.00"), Decimal("2000.00"))
    assert rows[1].quantity == Decimal("500")


def test_undated_rows_take_the_settlement_date(disnat_activity_xlsx):
    rows = parse(disnat_activity_xlsx).rows
    contribution, dividend, trust_dividend = rows[0], rows[6], rows[7]
    assert contribution.date == contribution.settlement_date == date(2026, 9, 2)
    assert dividend.date == trust_dividend.date == date(2026, 9, 30)


def test_transfers_follow_their_direction(disnat_activity_xlsx):
    rows = parse(disnat_activity_xlsx).rows
    transfer_in, transfer_out, internal = rows[5], rows[11], rows[12]
    assert transfer_in.quantity == Decimal("10")
    # The file says 4 for a transfer out: it leaves the account.
    assert transfer_out.quantity == Decimal("-4")
    assert (internal.symbol, internal.quantity, internal.amount) == ("", 0, Decimal("-100"))
    signed = parse(
        workbook(
            row(kind="TRANSFER IN", qty=-3, net=0),
            row(kind="INTERNAL TRANSFER", qty=-2, net=0),
        )
    ).rows
    assert [r.quantity for r in signed] == [Decimal("3"), Decimal("-2")]


def test_names_and_descriptions_lose_disnat_account_ids(disnat_activity_xlsx):
    rows = parse(disnat_activity_xlsx).rows
    transfer_in, transfer_out, internal = rows[5], rows[11], rows[12]
    assert transfer_in.name == transfer_out.name == "BMO AGGREGATE BOND INDEX ETF"
    assert transfer_in.description == "BMO AGGREGATE BOND INDEX ETF - TRSF"
    assert internal.description == "INTERNAL TRANSFER TO"
    assert not any("5MB" in r.description or "5MB" in r.name for r in rows)
    # Cash rows have no security name.
    assert (rows[0].symbol, rows[0].name) == ("", "")


def test_clean_security_name():
    assert (
        parser.clean_security_name("GLB X US DOLL CURR-A ETF - TRSF 5MBWGB1/5MBWGA3")
        == "GLB X US DOLL CURR-A ETF"
    )
    assert parser.clean_security_name("XYZ ETF 5MBWGB1 UNITS") == "XYZ ETF UNITS"
    assert parser.strip_disnat_accounts("TO 5MBWGB1/5MBWGA3 TODAY") == "TO TODAY"


def test_type_map():
    types = {
        "BUY": ("buy", "buy"),
        "sell": ("sell", "sell"),
        "DIVIDEND": ("cash", "dividend"),
        "TRUST  DIVIDEND": ("cash", "dividend"),
        "WITHHOLDING TAX": ("fee", "tax"),
        "CONTRIBUTION": ("cash", "deposit"),
        "DEPOSIT REC'D VIA CAISSE": ("cash", "deposit"),
        "TRANSFER IN": ("transfer", "transfer"),
        "TRANSFER OUT": ("transfer", "transfer"),
        "INTERNAL TRANSFER": ("transfer", "transfer"),
        "CANCELLATION": ("cash", "other"),
        "RETURN OF CAPITAL": ("cash", "other"),
        "": ("cash", "other"),
    }
    assert {kind: parser.DISNAT_ACTIVITY.kind(kind) for kind in types} == types


def test_sells_are_negative_and_buys_positive_whatever_the_file_says():
    rows = parse(
        workbook(
            row(kind="SELL", qty=3, price=31, net=93),
            row(kind="BUY", qty=-3, price=31, net=-93),
        )
    ).rows
    assert [r.quantity for r in rows] == [Decimal("-3"), Decimal("3")]


def test_garbage_and_undated_rows_are_skipped():
    result = parse(
        workbook(
            row(),
            ("Total", None, None, None, None, None, None, None, None, None, -30),
            ("As of 2026-10-31 22:21 GMT-04:00",),
            # A real trade date that can't be read is a footer, even with a settlement date.
            row(day="Generated 2026-10-31", settle=datetime(2026, 10, 31)),
            # No trade date and no settlement date: nothing to date it by.
            row(day="-", settle="-", kind="DIVIDEND", net=1),
            row(net="not a number"),
        )
    )
    assert len(result.rows) == 1
    assert result.skipped == 5


def test_text_cells_and_columns_in_any_order():
    header = ("Settlement Amount", "Transaction Type", "Trade Date", "Symbol", "Description")
    data = workbook(
        ("1,500.00", "CONTRIBUTION", "2026-10-01", "-", "Contribution", "", "-", "-"),
        header=(*header, "Quantity", "Price", "Settlement Date", "Account"),
    )
    (parsed,) = parse(data).rows
    assert (parsed.date, parsed.amount, parsed.subtype, parsed.currency) == (
        date(2026, 10, 1),
        Decimal("1500.00"),
        "deposit",
        "CAD",
    )
    assert parsed.settlement_date is None


def test_header_after_title_rows():
    data = workbook(row(), before=(("Transaction history",), ("Account: fake",), ()))
    assert len(parse(data).rows) == 1


def test_disnat_file_with_no_rows():
    with pytest.raises(ValidationError, match="no activity rows"):
        parse(workbook(("As of 2026-10-31",)))


def test_other_layouts_are_not_disnat(
    wealthsimple_activity_csv, qtrade_activity_xls, wealthsimple_investment_csv
):
    assert parse(wealthsimple_activity_csv).layout.name == "wealthsimple_activity"
    assert parse(qtrade_activity_xls).layout.name == "qtrade_activity"
    assert parse(wealthsimple_investment_csv) is None
    disnat = parser.DISNAT_ACTIVITY
    assert disnat.columns(list(parser.WEALTHSIMPLE_ACTIVITY.required)) is None
    assert disnat.columns(list(parser.QTRADE_ACTIVITY.required)) is None
    assert parser.WEALTHSIMPLE_ACTIVITY.columns(list(COLUMNS)) is None
    assert parser.QTRADE_ACTIVITY.columns(list(COLUMNS)) is None


def test_too_many_rows():
    with pytest.raises(ValidationError, match="more than 3 activity rows"):
        parser.parse(workbook(*[row()] * 4), 3)


# Upload


def test_upload_stages_an_activity_batch(tfsa, disnat_activity_xlsx):
    batch = upload(tfsa, disnat_activity_xlsx)
    assert batch.kind == BatchKind.INVESTMENT_ACTIVITY
    assert batch.parser == "disnat_activity"
    assert batch.bank == "Disnat"
    assert (batch.row_count, batch.skipped_count) == (14, 2)
    assert (batch.first_date, batch.last_date) == (date(2026, 9, 2), date(2026, 10, 16))
    rows = list(batch.investment_rows.all())
    assert len(rows) == 14
    assert not batch.rows.exists()
    # The fake card number and Disnat's account IDs are stripped before anything is saved.
    assert "4520123456789012" not in rows[0].description
    assert not any("5MB" in r.description or "5MB" in r.name for r in rows)
    # Both deposits (CAD and USD) put money into the TFSA; the USD row keeps its currency.
    assert [r.is_contribution for r in rows[:2]] == [True, True]
    assert {r.currency for r in rows} == {"CAD", "USD"}


def test_non_registered_rows_are_not_contributions(margin, disnat_activity_xlsx):
    batch = upload(margin, disnat_activity_xlsx)
    assert not batch.investment_rows.filter(is_contribution=True).exists()


def test_disnat_needs_an_investment_account(chequing, disnat_activity_xlsx):
    with pytest.raises(ValidationError, match="investment account"):
        upload(chequing, disnat_activity_xlsx)
    assert not ImportBatch.objects.exists()


def test_other_workbook_upload_is_refused(tfsa):
    with pytest.raises(ValidationError, match="isn't an activity export"):
        upload(tfsa, workbook(("x",), header=("Something",)))
    assert not ImportBatch.objects.exists()


# Confirm


def test_confirm_saves_the_ledger(alice, tfsa, disnat_activity_xlsx):
    batch = upload(tfsa, disnat_activity_xlsx)
    (confirmed,) = services.confirm_group(Actor.for_user(alice), batch.group)
    assert confirmed.status == BatchStatus.COMMITTED
    assert confirmed.committed_count == 14
    saved = InvestmentTransaction.objects.filter(account=tfsa)
    assert saved.count() == 14
    assert all(r.import_batch_id == batch.pk for r in saved)
    assert not Transaction.objects.exists()
    assert not PendingInvestmentRow.objects.exists()
    securities = {s.ticker: s for s in Security.objects.filter(user=alice).exclude(ticker="")}
    # Disnat's -C and -U suffixes are dropped from the securities' tickers.
    assert set(securities) == {"XEQT", "VFV", "AAPL", "ZAG"}
    assert securities["ZAG"].name == "BMO AGGREGATE BOND INDEX ETF"
    assert securities["VFV"].type == SecurityType.ETF
    assert securities["AAPL"].type == SecurityType.EQUITY
    aapl = saved.get(type="buy", security=securities["AAPL"])
    assert (aapl.currency, aapl.amount) == ("USD", Decimal("-451.00"))


def test_confirm_derives_holdings_in_both_currencies(alice, tfsa, disnat_activity_xlsx):
    batch = upload(tfsa, disnat_activity_xlsx)
    services.confirm_group(Actor.for_user(alice), batch.group)
    rows = {
        r.security.ticker or r.security.name: r
        for r in HoldingSnapshot.objects.filter(account=tfsa).select_related("security")
    }
    assert {r.date for r in rows.values()} == {date(2026, 10, 16)}
    assert {r.source for r in rows.values()} == {HoldingSource.DERIVED}
    # XEQT: 20 bought for 610 (commission included), 5 sold at average cost: 15 shares, cost
    # 457.50, valued at the last trade price 31. The dividend and cancellation rows' repeated
    # position sizes don't count.
    xeqt = rows["XEQT"]
    assert (xeqt.quantity, xeqt.price, xeqt.value, xeqt.book_cost, xeqt.currency) == (
        Decimal("15"),
        Decimal("31"),
        Decimal("465.00"),
        Decimal("457.50"),
        "CAD",
    )
    assert (rows["VFV"].quantity, rows["VFV"].value) == (Decimal("5"), Decimal("600.00"))
    # The USD position keeps its currency.
    aapl = rows["AAPL"]
    assert (aapl.quantity, aapl.value, aapl.book_cost, aapl.currency) == (
        Decimal("2"),
        Decimal("451.00"),
        Decimal("451.00"),
        "USD",
    )
    # ZAG: 10 transferred in (no cost), 4 transferred out.
    assert rows["ZAG"].quantity == Decimal("6")
    # Cash per currency: the CAD and USD settlement amounts.
    assert rows["Cash (CAD)"].value == Decimal("845.55")
    assert (rows["Cash (USD)"].value, rows["Cash (USD)"].currency) == (Decimal("49.44"), "USD")
    assert set(rows) == {"XEQT", "VFV", "AAPL", "ZAG", "Cash (CAD)", "Cash (USD)"}


def test_reimporting_flags_and_skips_duplicates(alice, tfsa, disnat_activity_xlsx):
    first = upload(tfsa, disnat_activity_xlsx)
    services.confirm_group(Actor.for_user(alice), first.group)
    again = upload(tfsa, disnat_activity_xlsx)
    assert again.investment_rows.filter(is_duplicate=True).count() == 14
    assert list(again.earlier_imports_of_same_file()) == [first]
    services.confirm_group(Actor.for_user(alice), again.group)
    again.refresh_from_db()
    assert again.committed_count == 0
    assert InvestmentTransaction.objects.count() == 14


def test_same_day_dividends_differing_by_settlement_are_not_duplicates(alice, tfsa):
    data = workbook(
        row(day="-", settle=datetime(2026, 9, 30), kind="DIVIDEND", qty=20, net=5),
        row(day="-", settle=datetime(2026, 10, 1), kind="DIVIDEND", qty=20, net=5),
    )
    batch = upload(tfsa, data)
    assert not batch.investment_rows.filter(is_duplicate=True).exists()


def test_the_same_rows_from_another_brokerage_are_not_duplicates(alice, tfsa):
    first = upload(tfsa, workbook(row()))
    services.confirm_group(Actor.for_user(alice), first.group)
    key = InvestmentTransaction.objects.get().plaid_investment_transaction_id
    (parsed,) = parse(workbook(row())).rows
    assert activity.fingerprint("disnat", parsed) == key
    assert activity.fingerprint("qtrade", parsed) != key


def test_undo_removes_the_ledger_and_derived_holdings(alice, tfsa, disnat_activity_xlsx):
    batch = upload(tfsa, disnat_activity_xlsx)
    services.confirm_group(Actor.for_user(alice), batch.group)
    services.undo_batch(Actor.for_user(alice), batch)
    batch.refresh_from_db()
    assert batch.status == BatchStatus.UNDONE
    assert not InvestmentTransaction.objects.exists()
    assert not HoldingSnapshot.objects.filter(account=tfsa).exists()
    again = upload(tfsa, disnat_activity_xlsx)
    assert not again.investment_rows.filter(is_duplicate=True).exists()


# Pages


def review_data(batch):
    return {f"activity_{r.pk}": "on" for r in batch.investment_rows.all() if not r.is_duplicate}


def test_upload_page_reviews_disnat(client_alice, tfsa, disnat_activity_xlsx):
    response = client_alice.post(
        reverse("import_upload"),
        {
            "account": tfsa.pk,
            "file": SimpleUploadedFile("activity.xlsx", disnat_activity_xlsx, XLSX_TYPE),
        },
    )
    batch = ImportBatch.objects.get()
    assert response.status_code == 302
    page = client_alice.get(batch.group.get_absolute_url())
    assert page.status_code == 200
    content = page.content.decode()
    assert "Disnat activity export into TFSA" in content
    assert "14 activity rows found" in content
    assert "VANGUARD S&amp;P 500 INDEX ETF" in content
    assert "USD" in content
    assert "Contribution" in content
    assert "4520123456789012" not in content
    assert "5MB" not in content


def test_upload_page_accepts_xlsx(client_alice, tfsa):
    content = client_alice.get(reverse("import_upload")).content.decode()
    assert ".xlsx" in content
    assert "Disnat" in content


def test_review_page_confirms_ticked_rows(client_alice, tfsa, disnat_activity_xlsx):
    batch = upload(tfsa, disnat_activity_xlsx)
    data = review_data(batch)
    data.pop(next(iter(data)))
    response = client_alice.post(batch.group.get_absolute_url(), data)
    assert response.status_code == 302
    batch.refresh_from_db()
    assert (batch.status, batch.committed_count) == (BatchStatus.COMMITTED, 13)
    detail = client_alice.get(batch.get_absolute_url())
    assert "13 investment transactions imported" in detail.content.decode()


def test_another_users_disnat_review_is_not_found(client, bob, tfsa, disnat_activity_xlsx):
    batch = upload(tfsa, disnat_activity_xlsx)
    client.force_login(bob)
    assert client.get(batch.group.get_absolute_url()).status_code == 404
    assert client.post(batch.group.get_absolute_url(), review_data(batch)).status_code == 404
    batch.refresh_from_db()
    assert batch.status == BatchStatus.PARSED
