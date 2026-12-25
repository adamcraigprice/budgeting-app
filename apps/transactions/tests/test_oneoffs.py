"""One-off spending: the automatic rule, the user's choice, totals, and the pages."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse

from apps.banking import services as banking
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.planning.models import RecurringDismissal, RecurringExpense, Trip
from apps.transactions import services
from apps.transactions.models import OneOff, Transaction
from apps.transactions.oneoffs import LARGE, USER, OneOffs

from .conftest import category

TODAY = date(2026, 10, 31)
YEAR_AGO = date(2025, 10, 31)


def spend(user, account, merchant, amount, day, cat=None, **fields):
    return services.create_transaction(
        Actor.for_user(user),
        account=account,
        date=day,
        merchant_name=merchant,
        amount=-Decimal(amount),
        category=cat,
        **fields,
    )


def history(user, account, cat, amount="100.00", count=5, merchant="Shop"):
    """`count` purchases of `amount` in `cat`, one a week from 2026-08-01."""
    for i in range(count):
        spend(user, account, f"{merchant} {i}", amount, date(2026, 8, 1) + timedelta(weeks=i), cat)


def found(user, first=YEAR_AGO, last=TODAY):
    return OneOffs.for_user(user, first, last)


def test_a_large_purchase_three_times_its_category_median_is_one_off(alice, visa):
    travel = category(alice, "Travel")
    history(alice, visa, travel)
    flight = spend(alice, visa, "Air Canada", "400.00", date(2026, 10, 10), travel)
    near = spend(alice, visa, "Hotel", "299.00", date(2026, 10, 11), travel)
    result = found(alice)
    reason = result.reason(flight)
    assert reason.kind == LARGE
    assert str(reason) == "4.0x your usual Travel purchase"
    assert reason.short == "large purchase"
    assert result.reason(near) is None  # 2.99x


def test_under_250_dollars_is_never_one_off_automatically(alice, visa):
    dining = category(alice, "Dining")
    history(alice, visa, dining, amount="20.00")
    under = spend(alice, visa, "Fancy", "249.99", date(2026, 10, 10), dining)
    at = spend(alice, visa, "Fancier", "250.00", date(2026, 10, 12), dining)
    result = found(alice)
    assert result.reason(under) is None
    assert result.reason(at).kind == LARGE


def test_a_thin_category_compares_against_every_expense(alice, visa):
    groceries, travel = category(alice, "Groceries"), category(alice, "Travel")
    history(alice, visa, groceries, amount="50.00")
    spend(alice, visa, "Train", "300.00", date(2026, 9, 1), travel)
    trip = spend(alice, visa, "Hotel", "600.00", date(2026, 10, 10), travel)
    reason = found(alice).reason(trip)
    # Every expense before it: five $50 and one $300, median $50.
    assert str(reason) == "12.0x your usual purchase"


def test_uncategorized_rows_compare_against_every_expense(alice, visa):
    history(alice, visa, category(alice, "Groceries"), amount="80.00")
    row = spend(alice, visa, "Mystery", "500.00", date(2026, 10, 10))
    assert str(found(alice).reason(row)) == "6.3x your usual purchase"  # 6.25, half up


def test_a_subcategory_compares_within_its_top_level_category(alice, visa):
    travel = category(alice, "Travel")
    flights = services.create_category(
        Actor.for_user(alice), name="Flights", kind="expense", parent=travel
    )
    history(alice, visa, travel, amount="200.00")
    row = spend(alice, visa, "Air Canada", "700.00", date(2026, 10, 10), flights)
    assert str(found(alice).reason(row)) == "3.5x your usual Travel purchase"


def test_only_the_12_months_before_count_and_never_the_row_itself(alice, visa):
    shopping = category(alice, "Shopping")
    for i in range(5):  # more than 12 months before the row
        spend(alice, visa, f"Old {i}", "10.00", date(2025, 9, 1) + timedelta(days=i), shopping)
    row = spend(alice, visa, "Laptop", "1500.00", date(2026, 10, 10), shopping)
    # Nothing in the window but the row itself: no median, so not a one-off.
    assert found(alice).reason(row) is None


def test_recurring_charges_are_never_one_off(alice, visa):
    rent = category(alice, "Rent")
    history(alice, visa, category(alice, "Groceries"), amount="50.00")
    # Rent each month: a regular run, so detection says recurring.
    for month in (8, 9, 10):
        last = spend(alice, visa, "Landlord", "1500.00", date(2026, month, 1), rent)
    assert found(alice).reason(last) is None
    # A recurring expense in the plan covers its merchant too.
    RecurringExpense.objects.create(
        user=alice, label="Insurance", amount="900.00", frequency="yearly", merchant="Intact"
    )
    premium = spend(alice, visa, "Intact", "900.00", date(2026, 10, 15))
    assert found(alice).reason(premium) is None


def test_a_dismissed_regular_run_can_be_one_off(alice, visa):
    history(alice, visa, category(alice, "Groceries"), amount="50.00")
    for month in (8, 9, 10):
        last = spend(alice, visa, "Contractor", "1500.00", date(2026, month, 2))
    RecurringDismissal.objects.create(
        user=alice, merchant_key="contractor", merchant_name="Contractor"
    )
    assert found(alice).reason(last).kind == LARGE


def test_the_users_choice_wins(alice, visa):
    travel = category(alice, "Travel")
    history(alice, visa, travel)
    small = spend(alice, visa, "Taxi", "30.00", date(2026, 10, 9), travel, one_off=OneOff.YES)
    big = spend(alice, visa, "Air Canada", "900.00", date(2026, 10, 10), travel, one_off="no")
    result = found(alice)
    assert result.reason(small).kind == USER
    assert str(result.reason(small)) == "Marked by you"
    assert result.reason(big) is None
    assert result.kept_in == [big]


def test_income_and_transfers_are_never_one_off(alice, chequing):
    pay = services.create_transaction(
        Actor.for_user(alice),
        account=chequing,
        date=date(2026, 10, 1),
        merchant_name="Employer",
        amount=Decimal("5000.00"),
        one_off="yes",
    )
    assert found(alice).reason(pay) is None


def test_usd_rows_count_in_cad_and_need_a_rate(alice, visa, usd_rates):
    shopping = category(alice, "Shopping")
    history(alice, visa, shopping, amount="50.00")
    usd = banking.create_account(
        Actor.for_user(alice), name="USD Visa", type="credit_card", currency="USD"
    )
    usd_rates({date(2026, 10, 10): "1.40"})
    priced = spend(alice, usd, "Apple", "200.00", date(2026, 10, 10), shopping)  # $280 CAD
    item = found(alice).items()[0]
    assert (item.transaction, item.cad) == (priced, Decimal("280.00"))


def test_status_does_not_depend_on_the_span_asked_for(alice, visa):
    travel = category(alice, "Travel")
    history(alice, visa, travel)
    row = spend(alice, visa, "Air Canada", "400.00", date(2026, 10, 10), travel)
    wide, narrow = found(alice), found(alice, row.date, row.date)
    assert wide.reason(row) == narrow.reason(row)


def test_a_merchant_is_a_bill_or_not_whatever_the_span(alice, visa, monkeypatch):
    """Three visits a month apart look like a bill until the later ones come in any old time."""
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *a: date(2026, 12, 24))
    Trip.objects.create(
        user=alice, name="Trip", start_date=date(2026, 10, 1), end_date=date(2026, 10, 31)
    )
    dining = category(alice, "Dining")
    days = [date(2026, 8, 18), date(2026, 9, 17), date(2026, 10, 18), date(2026, 12, 2)]
    rows = [spend(alice, visa, "Shawarma", "27.92", day, dining) for day in days]
    for first, last in ((YEAR_AGO, date(2026, 12, 24)), (date(2026, 8, 1), date(2026, 11, 30))):
        reason = found(alice, first, last).reason(rows[2])
        assert reason is not None and reason.trip == "Trip"


def test_totals_months_and_ids(alice, visa):
    travel = category(alice, "Travel")
    history(alice, visa, travel)
    sept = spend(alice, visa, "Air Canada", "400.00", date(2026, 9, 20), travel)
    october = spend(alice, visa, "Hotel", "600.00", date(2026, 10, 10), travel)
    marked = spend(alice, visa, "Taxi", "40.00", date(2026, 10, 11), travel, one_off="yes")
    result = found(alice)
    totals = result.totals()
    assert (totals.amount, totals.count) == (Decimal("1040.00"), 3)
    assert result.totals(date(2026, 10, 1), TODAY).amount == Decimal("640.00")
    assert result.excluded_ids() == {sept.pk, october.pk, marked.pk}
    months = result.by_month()
    assert [(m.month, m.total) for m in months] == [
        (date(2026, 10, 1), Decimal("640.00")),
        (date(2026, 9, 1), Decimal("400.00")),
    ]
    assert [i.transaction for i in months[0].items] == [marked, october]


def test_only_request_users_rows_count(alice, bob, visa):
    travel = category(alice, "Travel")
    history(alice, visa, travel)
    bob_visa = banking.create_account(Actor.for_user(bob), name="Visa", type="credit_card")
    spend(bob, bob_visa, "Air Canada", "900.00", date(2026, 10, 10), category(bob, "Travel"))
    assert found(alice).items() == []


# --- Setting it ---


def test_set_one_off_is_audited_and_checked(alice, bob, visa):
    row = spend(alice, visa, "Hotel", "40.00", date(2026, 10, 10))
    services.set_one_off(Actor.for_user(alice), row, OneOff.YES)
    assert Transaction.objects.get(pk=row.pk).one_off == "yes"
    assert AuditEvent.objects.filter(object_id=str(row.pk), action="update").exists()
    with pytest.raises(ValidationError):
        services.set_one_off(Actor.for_user(alice), row, "maybe")
    with pytest.raises(PermissionDenied):
        services.set_one_off(Actor.for_user(bob), row, OneOff.NO)


def test_the_transaction_form_saves_the_choice(client, alice, visa):
    client.force_login(alice)
    response = client.post(
        reverse("transaction_create"),
        {
            "account": visa.pk,
            "date": "2026-10-10",
            "merchant_name": "Air Canada",
            "direction": "out",
            "amount": "40.00",
            "category": "",
            "one_off": "yes",
            "notes": "",
        },
    )
    assert response.status_code == 302
    assert Transaction.objects.get(user=alice).one_off == "yes"


def test_imported_rows_can_change_it_too(client, alice, visa):
    row = spend(alice, visa, "Hotel", "40.00", date(2026, 10, 10))
    Transaction.objects.filter(pk=row.pk).update(source="import")
    client.force_login(alice)
    form = client.get(reverse("transaction_update", args=[row.pk])).context["form"]
    assert "one_off" in form.fields and "amount" not in form.fields
    client.post(
        reverse("transaction_update", args=[row.pk]),
        {"merchant_name": "Hotel", "category": "", "one_off": "no", "notes": ""},
    )
    assert Transaction.objects.get(pk=row.pk).one_off == "no"


def test_the_list_shows_a_badge(client, alice, visa):
    travel = category(alice, "Travel")
    history(alice, visa, travel)
    spend(alice, visa, "Air Canada", "400.00", date(2026, 10, 10), travel)
    client.force_login(alice)
    html = client.get(reverse("transaction_list")).content.decode()
    assert html.count("One-off · large purchase") == 1
    assert "One-off spending" in html


def test_the_detail_page_says_why(client, alice, visa):
    row = spend(alice, visa, "Taxi", "30.00", date(2026, 10, 9), one_off="yes")
    client.force_login(alice)
    html = client.get(row.get_absolute_url()).content.decode()
    assert "Yes, left out of forecasts" in html and "Marked by you" in html


def test_the_one_off_page_lists_marks_and_unmarks(client, alice, visa, monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *a: TODAY)
    travel = category(alice, "Travel")
    history(alice, visa, travel)
    flight = spend(alice, visa, "Air Canada", "400.00", date(2026, 10, 10), travel)
    client.force_login(alice)
    url = reverse("one_off_list")
    html = client.get(url).content.decode()
    assert "October 2026" in html and "4.0x your usual Travel purchase" in html
    assert "1 one-off in the last 12 months, $400.00" in html

    response = client.post(
        reverse("transaction_one_off", args=[flight.pk]), {"one_off": "no", "next": url}
    )
    assert response.url == url
    html = client.get(url).content.decode()
    assert "No one-off spending in the last 12 months" in html
    assert "Kept in by you" in html and "Mark one-off" in html

    client.post(reverse("transaction_one_off", args=[flight.pk]), {"one_off": "auto"})
    assert Transaction.objects.get(pk=flight.pk).one_off == "auto"


def test_the_one_off_page_ignores_an_off_site_next(client, alice, visa):
    row = spend(alice, visa, "Taxi", "30.00", date(2026, 10, 9))
    client.force_login(alice)
    response = client.post(
        reverse("transaction_one_off", args=[row.pk]),
        {"one_off": "yes", "next": "https://evil.example/"},
    )
    assert response.url == row.get_absolute_url()


def test_the_one_off_page_only_shows_request_users_rows(client, alice, bob, visa):
    travel = category(alice, "Travel")
    history(alice, visa, travel)
    spend(alice, visa, "Air Canada", "400.00", date.today(), travel, one_off="yes")
    client.force_login(bob)
    assert "Air Canada" not in client.get(reverse("one_off_list")).content.decode()
