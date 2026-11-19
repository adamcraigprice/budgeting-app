"""Wealthsimple activity exports: the parser, the upload into a review, confirm into the
investment ledger, duplicates and undo. Every file here is fake data in the layout taken from
wealth-sleuth's parser."""

from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.banking import services as banking
from apps.banking.models import InvestmentTransaction, Security, SecurityType
from apps.core.audit import Actor
from apps.imports import activity, services
from apps.imports.models import BatchKind, BatchStatus, ImportBatch, PendingInvestmentRow
from apps.imports.parsers import activity as parser
from apps.transactions.models import Transaction

HEADER = (
    "effective_date,settlement_date,activity_type,activity_sub_type,symbol,name,currency,"
    "quantity,unit_price,commission,net_cash_amount\n"
)


def csv(*lines, header=HEADER):
    return (header + "\n".join(lines) + "\n").encode()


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


def upload(actor_account, data, group=None):
    return services.create_batch(
        Actor.for_user(actor_account.user), actor_account, data, group=group
    )


# Parser


def test_parses_the_fixture(wealthsimple_activity_csv):
    result = parse(wealthsimple_activity_csv)
    assert result.layout.name == "wealthsimple_activity"
    # The blank line is ignored; the "As of ..." footer can't be dated, so it's skipped.
    assert result.skipped == 1
    kinds = [(row.type, row.subtype) for row in result.rows]
    assert kinds == [
        ("cash", "deposit"),
        ("buy", "buy"),
        ("buy", "buy"),
        ("buy", "buy"),
        ("cash", "dividend"),
        ("cash", "interest"),
        ("fee", "tax"),
        ("sell", "sell"),
        ("cash", "withdrawal"),
        ("transfer", "transfer"),
        ("transfer", "split"),
        ("cash", "other"),
    ]


def test_row_fields(wealthsimple_activity_csv):
    rows = parse(wealthsimple_activity_csv).rows
    buy = rows[1]
    assert buy.date == date(2026, 9, 3)
    assert buy.settlement_date == date(2026, 9, 4)
    assert buy.symbol == "XEQT.TO"
    assert buy.name == "iShares Core Equity ETF Portfolio"
    assert buy.quantity == Decimal("10")
    assert buy.price == Decimal("30.50")
    assert buy.amount == Decimal("-305.00")
    assert buy.currency == "CAD"
    # Rows keep their own currency.
    assert rows[3].currency == "USD"
    # A cash movement's quantity is its size (wealth-sleuth's rule); a cash row has no symbol.
    assert rows[0].quantity == Decimal("1000.00")
    assert rows[0].symbol == ""


def test_money_movement_sign_rule():
    """A negative MoneyMovement is a withdrawal, whatever its subtype says."""
    rows = parse(
        csv(
            "2026-10-01,,MoneyMovement,EFT,,,CAD,,,0,-50.00",
            "2026-10-02,,MoneyMovement,TRANSFER,,,CAD,,,0,-75.00",
            "2026-10-03,,MoneyMovement,E_TRFIN,,,CAD,,,0,20.00",
            "2026-10-04,,MoneyMovement,SOMETHING_NEW,,,CAD,,,0,20.00",
        )
    ).rows
    assert [(row.subtype, row.amount) for row in rows] == [
        ("withdrawal", Decimal("-50.00")),
        ("withdrawal", Decimal("-75.00")),
        ("deposit", Decimal("20.00")),
        ("other", Decimal("20.00")),
    ]
    assert rows[0].quantity == Decimal("50.00")


def test_sells_are_negative_and_buys_positive_whatever_the_file_says():
    rows = parse(
        csv(
            "2026-10-01,,Trade,SELL,VFV.TO,Vanguard S&P 500 ETF,CAD,3,100,0,300.00",
            "2026-10-01,,Trade,BUY,VFV.TO,Vanguard S&P 500 ETF,CAD,-3,100,0,-300.00",
        )
    ).rows
    assert [row.quantity for row in rows] == [Decimal("-3"), Decimal("3")]


def test_corporate_action_with_cash_is_other():
    rows = parse(
        csv(
            "2026-10-01,,CorporateAction,,TRP,TC Energy,CAD,5,,0,0",
            "2026-10-01,,CorporateAction,,TRP,TC Energy,CAD,0,,0,12.00",
        )
    ).rows
    assert [(row.type, row.subtype) for row in rows] == [("transfer", "split"), ("cash", "other")]


def test_header_columns_in_any_order_with_extras():
    data = csv(
        "Example,500.00,2026-10-01,MoneyMovement,EFT,CAD,,,,,,",
        header=(
            "account_name,net_cash_amount,effective_date,activity_type,activity_sub_type,"
            "currency,symbol,name,quantity,unit_price,commission,description\n"
        ),
    )
    (row,) = parse(data).rows
    assert row.amount == Decimal("500.00")
    assert row.subtype == "deposit"


def test_missing_currency_is_cad_and_commission_is_a_fee():
    (row,) = parse(
        csv("2026-10-01,,Trade,BUY,ZAG.TO,BMO Aggregate Bond ETF,,1,15,-4.95,-19.95")
    ).rows
    assert row.currency == "CAD"
    assert row.fees == Decimal("4.95")


def test_more_decimal_places():
    (row,) = parse(
        csv("2026-10-01,,Trade,BUY,XEQT.TO,iShares ETF,CAD,0.1234567891,30.123456789,0,-3.7183")
    ).rows
    assert row.quantity == Decimal("0.12345679")
    assert row.price == Decimal("30.12345679")
    assert row.amount == Decimal("-3.72")


def test_other_files_are_not_activity(wealthsimple_investment_csv, bmo_bank_csv):
    assert parse(wealthsimple_investment_csv) is None
    assert parse(bmo_bank_csv) is None


def test_activity_file_with_no_rows():
    with pytest.raises(ValidationError, match="no activity rows"):
        parse(csv(',,,,,,,,,,"As of 2026-10-31"'))


def test_symbol_normalisation():
    assert parser.normalise_symbol("xeqt.to") == "XEQT"
    assert parser.normalise_symbol("FN-U") == "FN"
    assert parser.normalise_symbol("AEM-C") == "AEM"
    assert parser.normalise_symbol("CASH") == "CASH"
    assert parser.clean_security_name("GLB X ETF - TRSF 5MBWGB1/5MBWGA3") == "GLB X ETF"


def test_security_type_from_name():
    assert parser.security_type("Global X High Interest Savings ETF") == SecurityType.ETF
    assert parser.security_type("Some Income Trust") == SecurityType.ETF
    assert parser.security_type("Apple Inc CDR") == SecurityType.EQUITY


# Upload


def test_upload_stages_an_activity_batch(tfsa, wealthsimple_activity_csv):
    batch = upload(tfsa, wealthsimple_activity_csv)
    assert batch.kind == BatchKind.INVESTMENT_ACTIVITY
    assert batch.parser == "wealthsimple_activity"
    assert batch.bank == "Wealthsimple"
    assert batch.row_count == 12
    assert batch.skipped_count == 1
    assert batch.first_date == date(2026, 9, 2)
    assert batch.last_date == date(2026, 10, 14)
    rows = list(batch.investment_rows.all())
    assert len(rows) == 12
    assert not batch.rows.exists()
    # Identifiers in descriptions are stripped before anything is saved.
    assert "000123456789" not in rows[0].description
    # The TFSA deposit counts as a contribution; the withdrawal is flagged too.
    assert rows[0].is_contribution
    assert rows[8].is_withdrawal and not rows[8].is_contribution
    # USD rows in a CAD account aren't refused.
    assert {row.currency for row in rows} == {"CAD", "USD"}


def test_non_registered_rows_are_not_contributions(margin, wealthsimple_activity_csv):
    batch = upload(margin, wealthsimple_activity_csv)
    assert not batch.investment_rows.filter(is_contribution=True).exists()
    assert not any(row.is_withdrawal for row in batch.investment_rows.all())


def test_activity_needs_an_investment_account(chequing, wealthsimple_activity_csv):
    with pytest.raises(ValidationError, match="investment account"):
        upload(chequing, wealthsimple_activity_csv)
    assert not ImportBatch.objects.exists()


def test_review_cap_counts_activity_rows(tfsa, wealthsimple_activity_csv, monkeypatch):
    first = upload(tfsa, wealthsimple_activity_csv)
    monkeypatch.setattr(services.parsers, "MAX_ROWS", 20)
    with pytest.raises(ValidationError, match="already has 12 rows"):
        upload(tfsa, wealthsimple_activity_csv, group=first.group)


# Confirm


def test_confirm_saves_the_ledger(alice, tfsa, wealthsimple_activity_csv):
    batch = upload(tfsa, wealthsimple_activity_csv)
    (confirmed,) = services.confirm_group(Actor.for_user(alice), batch.group)
    assert confirmed.status == BatchStatus.COMMITTED
    assert confirmed.committed_count == 12
    saved = InvestmentTransaction.objects.filter(account=tfsa).order_by("date", "created_at")
    assert saved.count() == 12
    assert all(row.import_batch_id == batch.pk for row in saved)
    assert all(
        row.plaid_investment_transaction_id.startswith(InvestmentTransaction.IMPORT_PREFIX)
        for row in saved
    )
    # Never budget transactions, and the staging rows are gone.
    assert not Transaction.objects.exists()
    assert not PendingInvestmentRow.objects.exists()
    deposit = saved.get(subtype="deposit")
    assert deposit.is_contribution and deposit.security is None
    buy = saved.filter(type="buy").get(currency="CAD", price=Decimal("30.50"))
    assert buy.security.ticker == "XEQT"
    assert buy.quantity == Decimal("10")


def test_confirm_makes_one_security_per_normalised_symbol(alice, tfsa, wealthsimple_activity_csv):
    batch = upload(tfsa, wealthsimple_activity_csv)
    services.confirm_group(Actor.for_user(alice), batch.group)
    securities = {
        security.ticker: security
        for security in Security.objects.filter(user=alice).exclude(ticker="")
    }
    assert set(securities) == {"XEQT", "CASH", "AAPL"}
    # The derived holdings' cash rows have their own securities, one per currency.
    assert set(Security.objects.filter(ticker="").values_list("name", flat=True)) == {
        "Cash (CAD)",
        "Cash (USD)",
    }
    # Wealthsimple's CASH is a high-interest savings ETF, not cash.
    assert securities["CASH"].type == SecurityType.ETF
    assert securities["AAPL"].type == SecurityType.EQUITY
    assert InvestmentTransaction.objects.filter(security=securities["XEQT"]).count() == 4


def test_confirm_reuses_an_existing_security(alice, tfsa, wealthsimple_activity_csv):
    existing = banking.manual_security(
        Actor.for_user(alice), alice, name="My XEQT", ticker="xeqt", type=SecurityType.ETF
    )
    batch = upload(tfsa, wealthsimple_activity_csv)
    services.confirm_group(Actor.for_user(alice), batch.group)
    assert Security.objects.filter(user=alice, ticker="XEQT").get() == existing
    existing.refresh_from_db()
    assert existing.name == "My XEQT"


def test_confirm_skips_unticked_rows(alice, tfsa, wealthsimple_activity_csv):
    batch = upload(tfsa, wealthsimple_activity_csv)
    first = batch.investment_rows.first()
    services.confirm_group(Actor.for_user(alice), batch.group, excluded=[first.pk])
    batch.refresh_from_db()
    assert batch.committed_count == 11
    assert not InvestmentTransaction.objects.filter(subtype="deposit").exists()


def test_reimporting_flags_and_skips_duplicates(alice, tfsa, wealthsimple_activity_csv):
    first = upload(tfsa, wealthsimple_activity_csv)
    services.confirm_group(Actor.for_user(alice), first.group)
    again = upload(tfsa, wealthsimple_activity_csv)
    assert again.investment_rows.filter(is_duplicate=True).count() == 12
    assert list(again.earlier_imports_of_same_file()) == [first]
    services.confirm_group(Actor.for_user(alice), again.group)
    again.refresh_from_db()
    assert again.committed_count == 0
    assert InvestmentTransaction.objects.count() == 12


def test_overlapping_files_in_one_review_save_each_row_once(alice, tfsa):
    one = csv(
        "2026-10-01,,MoneyMovement,EFT,,,CAD,,,0,100.00",
        "2026-10-02,,Interest,,,,CAD,,,0,0.10",
    )
    two = csv(
        "2026-10-02,,Interest,,,,CAD,,,0,0.10",
        "2026-10-03,,Interest,,,,CAD,,,0,0.20",
    )
    first = upload(tfsa, one)
    upload(tfsa, two, group=first.group)
    confirmed = services.confirm_group(Actor.for_user(alice), first.group)
    assert sorted(batch.committed_count for batch in confirmed) == [1, 2]
    assert InvestmentTransaction.objects.count() == 3


def test_mixed_review_confirms_both_kinds(alice, tfsa, chequing, bmo_bank_csv):
    statement = services.create_batch(Actor.for_user(alice), chequing, bmo_bank_csv)
    upload(tfsa, csv("2026-10-01,,MoneyMovement,EFT,,,CAD,,,0,100.00"), group=statement.group)
    confirmed = services.confirm_group(Actor.for_user(alice), statement.group)
    assert {batch.kind for batch in confirmed} == {BatchKind.TRANSACTIONS, "activity"}
    assert Transaction.objects.filter(account=chequing).exists()
    assert InvestmentTransaction.objects.filter(account=tfsa).count() == 1


def test_undo_removes_the_ledger_rows(alice, tfsa, wealthsimple_activity_csv):
    batch = upload(tfsa, wealthsimple_activity_csv)
    services.confirm_group(Actor.for_user(alice), batch.group)
    services.undo_batch(Actor.for_user(alice), batch)
    batch.refresh_from_db()
    assert batch.status == BatchStatus.UNDONE
    assert not InvestmentTransaction.objects.exists()
    # Importing it again after undo isn't a duplicate.
    again = upload(tfsa, wealthsimple_activity_csv)
    assert not again.investment_rows.filter(is_duplicate=True).exists()


def test_confirm_activity_directly_needs_an_activity_batch(alice, chequing, bmo_bank_csv):
    statement = services.create_batch(Actor.for_user(alice), chequing, bmo_bank_csv)
    with pytest.raises(ValidationError):
        activity.confirm(Actor.for_user(alice), statement)


# Pages


def review_data(batch):
    return {
        f"activity_{row.pk}": "on" for row in batch.investment_rows.all() if not row.is_duplicate
    }


def test_upload_page_reviews_activity(client_alice, tfsa, wealthsimple_activity_csv):
    response = client_alice.post(
        reverse("import_upload"),
        {
            "account": tfsa.pk,
            "file": SimpleUploadedFile("activity.csv", wealthsimple_activity_csv, "text/csv"),
        },
    )
    batch = ImportBatch.objects.get()
    assert response.status_code == 302
    page = client_alice.get(batch.group.get_absolute_url())
    assert page.status_code == 200
    content = page.content.decode()
    assert "Wealthsimple activity export into TFSA" in content
    assert "12 activity rows found" in content
    assert "XEQT.TO" in content
    assert "Contribution" in content and "Withdrawal" in content
    assert "50.0125" in content
    assert "000123456789" not in content
    assert "FAKE00001" not in content


def test_review_page_confirms_ticked_rows(client_alice, tfsa, wealthsimple_activity_csv):
    batch = upload(tfsa, wealthsimple_activity_csv)
    data = review_data(batch)
    data.pop(next(iter(data)))
    response = client_alice.post(batch.group.get_absolute_url(), data)
    assert response.status_code == 302
    batch.refresh_from_db()
    assert batch.status == BatchStatus.COMMITTED
    assert batch.committed_count == 11
    detail = client_alice.get(batch.get_absolute_url())
    assert detail.status_code == 200
    assert "11 investment transactions imported" in detail.content.decode()
    assert "investment ledger" in detail.content.decode()
    undo = client_alice.get(reverse("import_undo", args=[batch.pk]))
    assert "11 investment transactions" in undo.content.decode()


def test_review_page_shows_duplicates_without_a_checkbox(
    client_alice, alice, tfsa, wealthsimple_activity_csv
):
    first = upload(tfsa, wealthsimple_activity_csv)
    services.confirm_group(Actor.for_user(alice), first.group)
    again = upload(tfsa, wealthsimple_activity_csv)
    page = client_alice.get(again.group.get_absolute_url())
    assert page.content.decode().count("Already imported") == 12
    assert 'name="activity_' not in page.content.decode()


def test_another_users_activity_review_is_not_found(client, bob, tfsa, wealthsimple_activity_csv):
    batch = upload(tfsa, wealthsimple_activity_csv)
    client.force_login(bob)
    assert client.get(batch.group.get_absolute_url()).status_code == 404
    assert client.post(batch.group.get_absolute_url(), review_data(batch)).status_code == 404
    batch.refresh_from_db()
    assert batch.status == BatchStatus.PARSED
