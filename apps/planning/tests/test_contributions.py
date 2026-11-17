"""Contribution room (planning/contributions.py) and its pages."""

from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.banking.models import Account, InvestmentTransaction
from apps.core.audit import Actor
from apps.planning import contributions
from apps.planning.contributions import Book, room_year
from apps.planning.models import ContributionRoom
from apps.transactions.models import Transaction
from apps.users import services as user_services

TODAY = date(2026, 10, 26)


def account(user, kind, currency="CAD"):
    return Account.objects.create(user=user, name=f"My {kind}", type=kind, currency=currency)


def move(user, where, day, amount):
    """A transaction in `where` (money in positive); its flow is worked out on save."""
    return Transaction.objects.create(
        user=user,
        account=where,
        date=day,
        amount=Decimal(amount),
        currency=where.currency,
        merchant_name="Deposit" if Decimal(amount) > 0 else "Withdrawal",
        kind="income" if Decimal(amount) > 0 else "expense",
    )


def room(user, kind, year, amount, note=""):
    return ContributionRoom.objects.create(
        user=user, kind=kind, year=year, room=Decimal(amount), note=note
    )


def year_of(book, kind, year):
    return next(y for y in book[kind].years if y.year == year)


def figures(year_room):
    return (year_room.room, year_room.basis, year_room.contributed, year_room.left)


# --- Room years ---


def test_rrsp_first_60_days_count_toward_the_year_before():
    assert room_year("rrsp", date(2026, 3, 1)) == 2025  # day 60
    assert room_year("rrsp", date(2026, 3, 2)) == 2026
    assert room_year("rrsp", date(2028, 2, 29)) == 2027  # leap year: day 60
    assert room_year("rrsp", date(2028, 3, 1)) == 2028
    assert room_year("tfsa", date(2026, 1, 5)) == 2026
    assert contributions.period("rrsp", 2026) == (date(2026, 3, 2), date(2027, 3, 1))
    assert contributions.period("rrsp", 2027) == (date(2027, 3, 2), date(2028, 2, 29))


# --- TFSA ---


def test_tfsa_needs_one_entered_year_then_estimates(alice):
    tfsa = account(alice, "tfsa")
    move(alice, tfsa, date(2026, 2, 1), "1000.00")
    book = Book(alice, TODAY)
    current = book["tfsa"].current
    assert (current.room, current.basis, current.contributed) == (None, None, Decimal("1000.00"))
    assert book["tfsa"].needs == "room" and current.warning is None

    room(alice, "tfsa", 2025, "20000.00")
    move(alice, tfsa, date(2025, 3, 1), "5000.00")
    move(alice, tfsa, date(2025, 6, 1), "-1500.00")
    book = Book(alice, TODAY)
    assert figures(year_of(book, "tfsa", 2025)) == (
        Decimal("20000.00"),
        "entered",
        Decimal("5000.00"),
        Decimal("15000.00"),
    )
    # 15,000 unused + 1,500 withdrawn last year + the 2026 limit of 7,000.
    assert figures(book["tfsa"].current) == (
        Decimal("23500.00"),
        "estimate",
        Decimal("1000.00"),
        Decimal("22500.00"),
    )
    assert book["tfsa"].needs is None
    assert year_of(book, "tfsa", 2025).withdrawn == Decimal("1500.00")


def test_an_entered_figure_always_wins(alice):
    account(alice, "tfsa")
    room(alice, "tfsa", 2025, "20000.00")
    room(alice, "tfsa", 2026, "100.00")
    current = Book(alice, TODAY)["tfsa"].current
    assert (current.room, current.basis) == (Decimal("100.00"), "entered")


def test_a_year_past_the_table_takes_the_latest_limit(alice):
    account(alice, "tfsa")
    room(alice, "tfsa", 2026, "7000.00")
    later = Book(alice, date(2027, 6, 1))["tfsa"].current
    assert (later.room, later.limit_assumed) == (Decimal("14000.00"), True)


def test_accounts_of_one_type_are_pooled_and_other_users_dont_count(alice, bob):
    first, second = account(alice, "tfsa"), account(alice, "tfsa")
    move(alice, first, date(2026, 1, 10), "4000.00")
    move(alice, second, date(2026, 2, 10), "2600.00")
    move(bob, account(bob, "tfsa"), date(2026, 2, 10), "9999.00")
    room(alice, "tfsa", 2026, "7000.00")
    current = Book(alice, TODAY)["tfsa"].current
    assert (current.contributed, current.left) == (Decimal("6600.00"), Decimal("400.00"))
    assert current.warning.level == "near"
    assert current.warning.text == "Only $400.00 of TFSA room left."


def test_tfsa_excess_warns_with_the_penalty(alice):
    move(alice, account(alice, "tfsa"), date(2026, 1, 10), "7500.00")
    room(alice, "tfsa", 2026, "7000.00")
    book = Book(alice, TODAY)
    warning = book["tfsa"].current.warning
    assert warning.level == "over"
    assert warning.text.startswith("Over your TFSA room by $500.00. CRA charges 1% a month")
    assert [w for _, w in book.warnings] == [warning]
    # The excess carries into next year's estimate.
    assert Book(alice, date(2027, 1, 5))["tfsa"].current.room == Decimal("6500.00")


def test_income_rows_and_own_transfers_dont_count(alice):
    from apps.transactions import services as tx
    from apps.transactions.models import Category

    tfsa, other = account(alice, "tfsa"), account(alice, "tfsa")
    interest = move(alice, tfsa, date(2026, 3, 1), "12.00")
    dividends = Category.objects.get(user=alice, name="Interest & dividends")
    tx.recategorize(Actor.for_user(alice), interest, dividends)
    out = move(alice, tfsa, date(2026, 4, 1), "-1000.00")
    into = move(alice, other, date(2026, 4, 1), "1000.00")
    tx.mark_transfer(Actor.for_user(alice), out, pair=into)
    current = Book(alice, TODAY)["tfsa"].current
    assert (current.contributed, current.withdrawn) == (Decimal("0.00"), Decimal("0.00"))


# --- FHSA ---


def test_fhsa_estimate_from_the_opening_year_with_carryforward(alice):
    fhsa = account(alice, "fhsa")
    user_services.set_fhsa_settings(
        Actor.for_user(alice), opened_year=2024, contributed_before=None
    )
    move(alice, fhsa, date(2024, 5, 1), "3000.00")
    book = Book(alice, TODAY)
    assert [y.year for y in book["fhsa"].years] == [2024, 2025, 2026]
    assert year_of(book, "fhsa", 2024).room == Decimal("8000.00")
    assert year_of(book, "fhsa", 2025).room == Decimal("13000.00")  # 8,000 + 5,000 unused
    assert book["fhsa"].current.room == Decimal("16000.00")  # carryforward capped at 8,000
    assert book["fhsa"].current.basis == "estimate"
    assert book["fhsa"].lifetime_contributed == Decimal("3000.00")


def test_fhsa_without_an_opening_year_asks_for_it(alice):
    account(alice, "fhsa")
    section = Book(alice, TODAY)["fhsa"]
    assert (section.current.room, section.needs) == (None, "opened_year")


def test_fhsa_contributions_before_tracking_count_in_the_year_before(alice):
    fhsa = account(alice, "fhsa")
    user_services.set_fhsa_settings(
        Actor.for_user(alice), opened_year=2023, contributed_before=Decimal("16000.00")
    )
    move(alice, fhsa, date(2025, 2, 1), "1000.00")
    book = Book(alice, TODAY)
    lump = year_of(book, "fhsa", 2024)
    assert (lump.room, lump.before_tracking, lump.contributed) == (
        Decimal("16000.00"),
        Decimal("16000.00"),
        Decimal("16000.00"),
    )
    assert year_of(book, "fhsa", 2025).room == Decimal("8000.00")
    assert book["fhsa"].current.room == Decimal("15000.00")  # 8,000 + 7,000 unused
    assert book["fhsa"].lifetime_contributed == Decimal("17000.00")


def test_fhsa_estimate_never_passes_the_lifetime_limit(alice):
    account(alice, "fhsa")
    user_services.set_fhsa_settings(
        Actor.for_user(alice), opened_year=2023, contributed_before=Decimal("35000.00")
    )
    room(alice, "fhsa", 2025, "35000.00")  # the lump lands in 2025 (no FHSA rows yet)
    book = Book(alice, TODAY)
    assert year_of(book, "fhsa", 2025).contributed == Decimal("35000.00")
    assert book["fhsa"].current.room == Decimal("5000.00")
    assert book["fhsa"].lifetime_left == Decimal("5000.00")


def test_fhsa_excess_warns(alice):
    fhsa = account(alice, "fhsa")
    room(alice, "fhsa", 2026, "8000.00")
    move(alice, fhsa, date(2026, 3, 1), "8000.01")
    warning = Book(alice, TODAY)["fhsa"].current.warning
    assert warning.level == "over" and "FHSA room by $0.01" in warning.text


# --- RRSP ---


def test_rrsp_counts_the_noa_period_and_shows_a_minimum(alice):
    rrsp = account(alice, "rrsp")
    room(alice, "rrsp", 2025, "10000.00")
    move(alice, rrsp, date(2025, 2, 1), "500.00")  # first 60 days: toward 2024
    move(alice, rrsp, date(2025, 4, 1), "3000.00")
    move(alice, rrsp, date(2026, 2, 15), "2000.00")  # toward 2025
    move(alice, rrsp, date(2026, 6, 1), "1000.00")
    book = Book(alice, TODAY)
    assert year_of(book, "rrsp", 2024).contributed == Decimal("500.00")
    assert figures(year_of(book, "rrsp", 2025)) == (
        Decimal("10000.00"),
        "entered",
        Decimal("5000.00"),
        Decimal("5000.00"),
    )
    current = book["rrsp"].current
    assert figures(current) == (
        Decimal("5000.00"),
        "minimum",
        Decimal("1000.00"),
        Decimal("4000.00"),
    )
    assert book["rrsp"].needs == "room" and current.warning is None


def test_rrsp_warnings_allow_2000_over(alice):
    rrsp = account(alice, "rrsp")
    room(alice, "rrsp", 2026, "1000.00")
    move(alice, rrsp, date(2026, 4, 1), "2500.00")
    notice = Book(alice, TODAY)["rrsp"].current.warning
    assert notice.level == "notice" and notice.text.startswith("$1,500.00 over your RRSP")
    move(alice, rrsp, date(2026, 5, 1), "1000.00")
    over = Book(alice, TODAY)["rrsp"].current.warning
    assert over.level == "over"
    assert over.text.startswith("Over your RRSP deduction limit by $2,500.00: $500.00 past")


def test_rrsp_minimum_notes_when_passed(alice):
    rrsp = account(alice, "rrsp")
    room(alice, "rrsp", 2025, "1000.00")
    move(alice, rrsp, date(2026, 4, 1), "1200.00")
    warning = Book(alice, TODAY)["rrsp"].current.warning
    assert warning.level == "notice" and "notice of assessment" in warning.text


# --- Sources and currency ---


def test_plaid_investment_activity_counts_and_replaces_transactions_from_its_first_day(alice):
    tfsa = account(alice, "tfsa")
    room(alice, "tfsa", 2026, "7000.00")
    move(alice, tfsa, date(2026, 1, 5), "100.00")  # before Plaid's history: counts
    move(alice, tfsa, date(2026, 5, 1), "999.00")  # Plaid covers it: left out
    for n, (day, kind, subtype, amount, flag) in enumerate(
        [
            (date(2026, 2, 1), "cash", "contribution", "2000.00", True),
            (date(2026, 3, 1), "cash", "withdrawal", "-300.00", False),
            (date(2026, 3, 2), "cash", "dividend", "40.00", False),
            (date(2026, 3, 3), "buy", "buy", "-1500.00", False),
        ]
    ):
        InvestmentTransaction.objects.create(
            user=alice,
            account=tfsa,
            plaid_investment_transaction_id=f"inv-{n}",
            date=day,
            type=kind,
            subtype=subtype,
            amount=Decimal(amount),
            currency="CAD",
            is_contribution=flag,
        )
    current = Book(alice, TODAY)["tfsa"].current
    assert (current.contributed, current.withdrawn) == (Decimal("2100.00"), Decimal("300.00"))


def test_usd_contributions_convert_on_their_date_or_are_left_out(alice, usd_rates):
    usd = account(alice, "rrsp", currency="USD")
    room(alice, "rrsp", 2026, "10000.00")
    usd_rates({date(2026, 4, 1): "1.350000"})
    move(alice, usd, date(2026, 4, 1), "100.00")
    current = Book(alice, TODAY)["rrsp"].current
    assert (current.contributed, current.unconverted) == (Decimal("135.00"), 0)


def test_usd_with_no_rate_is_left_out_and_counted(alice, valet_down):
    usd = account(alice, "tfsa", currency="USD")
    move(alice, usd, date(2026, 4, 1), "100.00")
    current = Book(alice, TODAY)["tfsa"].current
    assert (current.contributed, current.unconverted) == (Decimal("0.00"), 1)


def test_nothing_set_up_shows_no_sections(alice):
    book = Book(alice, TODAY)
    assert book.shown == [] and book.warnings == []


# --- Pages ---


THIS_YEAR = timezone.localdate().year


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


def test_page_shows_each_type_in_use(signed_in, alice):
    move(alice, account(alice, "tfsa"), date(THIS_YEAR, 1, 10), "7500.00")
    room(alice, "tfsa", THIS_YEAR, "7000.00", note="From My Account")
    response = signed_in.get(reverse("contribution_room"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "TFSA · " in body and "Over by $500.00" in body and "From My Account" in body
    assert "FHSA · " not in body and "Enter FHSA room" in body
    assert [s.kind for s in response.context["sections"]] == ["tfsa"]


def test_empty_page(signed_in):
    body = signed_in.get(reverse("contribution_room")).content.decode()
    assert "No TFSA, FHSA or RRSP accounts yet" in body


def test_enter_edit_and_delete_room(signed_in, alice):
    url = reverse("room_create") + "?kind=rrsp&year=2025"
    page = signed_in.get(url)
    initial = page.context["form"].initial
    assert (initial["year"], initial["kind"]) == (2025, "rrsp")
    assert b"notice of assessment" in page.content
    response = signed_in.post(
        url, {"kind": "rrsp", "year": "2025", "room": "12000.50", "note": "NOA 2024"}
    )
    assert response.status_code == 302
    row = ContributionRoom.objects.get(user=alice)
    assert (row.kind, row.year, row.room, row.note) == (
        "rrsp",
        2025,
        Decimal("12000.50"),
        "NOA 2024",
    )
    again = signed_in.post(url, {"kind": "rrsp", "year": "2025", "room": "1", "note": ""})
    assert b"You already entered room" in again.content
    bad = signed_in.post(url, {"kind": "fhsa", "year": "2022", "room": "1", "note": ""})
    assert b"FHSAs started in 2023" in bad.content
    numbers = signed_in.post(url, {"kind": "tfsa", "year": "2024", "room": "1", "note": "12345678"})
    assert numbers.status_code == 200 and ContributionRoom.objects.count() == 1
    signed_in.post(
        reverse("room_update", args=[row.pk]),
        {"kind": "rrsp", "year": "2025", "room": "9000", "note": ""},
    )
    row.refresh_from_db()
    assert row.room == Decimal("9000.00")
    assert signed_in.get(reverse("room_delete", args=[row.pk])).status_code == 200
    signed_in.post(reverse("room_delete", args=[row.pk]))
    assert not ContributionRoom.objects.exists()


def test_fhsa_settings_page(signed_in, alice):
    url = reverse("fhsa_settings")
    assert signed_in.get(url).status_code == 200
    response = signed_in.post(url, {"opened_year": "2024", "contributed_before": "2500"})
    assert response.status_code == 302
    settings = user_services.settings_for(alice)
    assert (settings.fhsa_opened_year, settings.fhsa_contributed_before) == (
        2024,
        Decimal("2500.00"),
    )
    refused = signed_in.post(url, {"opened_year": "2022"})
    assert refused.status_code == 200
    assert user_services.settings_for(alice).fhsa_opened_year == 2024
    signed_in.post(url, {"opened_year": "", "contributed_before": ""})
    assert user_services.settings_for(alice).fhsa_opened_year is None
    assert b"FHSA details" in signed_in.get(reverse("settings")).content


def test_home_needs_you_line_only_with_a_warning(signed_in, alice):
    tfsa = account(alice, "tfsa")
    room(alice, "tfsa", THIS_YEAR, "7000.00")
    move(alice, tfsa, date(THIS_YEAR, 1, 10), "1000.00")
    assert b'data-need="room"' not in signed_in.get(reverse("home")).content
    move(alice, tfsa, date(THIS_YEAR, 1, 11), "6700.00")
    body = signed_in.get(reverse("home")).content.decode()
    assert 'data-need="room"' in body and "Over your TFSA room by $700.00" in body
    assert f'href="{reverse("contribution_room")}"' in body


def test_account_page_notes_the_pooled_room(signed_in, alice):
    tfsa = account(alice, "tfsa")
    room(alice, "tfsa", THIS_YEAR, "7000.00")
    move(alice, tfsa, date(THIS_YEAR, 1, 10), "1000.00")
    body = signed_in.get(tfsa.get_absolute_url()).content.decode()
    assert "TFSA room in" in body and "$6,000.00 left" in body
    chequing = account(alice, "chequing")
    assert b"room-heading" not in signed_in.get(chequing.get_absolute_url()).content
