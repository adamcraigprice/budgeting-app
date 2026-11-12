"""Trips: the model's rules, audited services, the Trips pages, and how a trip makes its
expenses one-off (except recurring bills, and never against the user's choice)."""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.urls import reverse

from apps.banking import services as banking
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.planning import services
from apps.planning.models import RecurringExpense, Trip
from apps.transactions import services as transactions
from apps.transactions.models import Category
from apps.transactions.oneoffs import LARGE, TRIP, USER, OneOffs

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 31)
YEAR_AGO = date(2025, 10, 31)


@pytest.fixture
def visa(alice):
    return banking.create_account(Actor.for_user(alice), name="Visa", type="credit_card")


def trip(user, name="Montreal", start=date(2026, 9, 10), end=date(2026, 9, 14)):
    return services.create_trip(Actor.for_user(user), name=name, start_date=start, end_date=end)


def spend(user, account, merchant, amount, day, cat=None, **fields):
    return transactions.create_transaction(
        Actor.for_user(user),
        account=account,
        date=day,
        merchant_name=merchant,
        amount=-Decimal(amount),
        category=cat,
        **fields,
    )


def found(user, first=YEAR_AGO, last=TODAY):
    return OneOffs.for_user(user, first, last)


class TestModel:
    def test_end_before_start_is_refused(self, alice):
        with pytest.raises(ValidationError) as error:
            trip(alice, start=date(2026, 9, 10), end=date(2026, 9, 9))
        assert "before the start" in error.value.message_dict["end_date"][0]

    def test_at_most_90_days_counting_both_ends(self, alice):
        start = date(2026, 1, 1)
        ok = trip(alice, start=start, end=start + timedelta(days=89))
        assert ok.days == 90
        with pytest.raises(ValidationError) as error:
            trip(alice, start=start, end=start + timedelta(days=90))
        assert "at most 90 days" in error.value.message_dict["end_date"][0]
        one_day = trip(alice, start=start, end=start)
        assert one_day.days == 1

    def test_name_is_encrypted_at_rest_and_refuses_account_numbers(self, alice):
        trip(alice, name="Secret Kyoto")
        with connection.cursor() as cursor:
            cursor.execute("SELECT name FROM planning_trip")
            (stored,) = cursor.fetchone()
        assert "Kyoto" not in stored
        with pytest.raises(ValidationError):
            trip(alice, name="Card 4520123456789012")


class TestServices:
    def test_create_update_delete_are_audited_without_the_name(self, alice):
        actor = Actor.for_user(alice)
        row = trip(alice, name="Kyoto")
        services.update_trip(actor, row, end_date=date(2026, 9, 20))
        services.delete_trip(actor, row)
        events = AuditEvent.objects.filter(object_type="planning.trip").order_by("created_at")
        assert [e.action for e in events] == ["create", "update", "delete"]
        assert "Kyoto" not in json.dumps([e.changes for e in events])
        assert not Trip.objects.exists()

    def test_another_users_trip_cant_be_changed(self, alice, bob):
        row = trip(alice)
        with pytest.raises(PermissionDenied):
            services.update_trip(Actor.for_user(bob), row, name="Taken")
        with pytest.raises(PermissionDenied):
            services.delete_trip(Actor.for_user(bob), row)
        row.refresh_from_db()
        assert row.name == "Montreal"


class TestOneOffs:
    def test_every_expense_in_the_dates_is_one_off_whatever_its_size(self, alice, visa):
        trip(alice)
        before = spend(alice, visa, "Cafe", "8.00", date(2026, 9, 9))
        first = spend(alice, visa, "Taxi", "30.00", date(2026, 9, 10))
        last = spend(alice, visa, "Poutine", "15.00", date(2026, 9, 14))
        after = spend(alice, visa, "Cafe", "8.00", date(2026, 9, 15))
        result = found(alice)
        reason = result.reason(first)
        assert reason.kind == TRIP
        assert str(reason) == "In trip: Montreal"
        assert reason.short == "trip"
        assert result.reason(last).kind == TRIP
        assert result.reason(before) is None and result.reason(after) is None

    def test_recurring_bills_inside_a_trip_stay_in(self, alice, visa):
        rent = Category.objects.get(user=alice, name="Rent")
        for month in (7, 8, 9):
            bill = spend(alice, visa, "Landlord", "1500.00", date(2026, month, 12), rent)
        RecurringExpense.objects.create(
            user=alice, label="Phone", amount="60.00", frequency="monthly", merchant="Fido"
        )
        phone = spend(alice, visa, "Fido", "60.00", date(2026, 9, 11))
        trip(alice)
        result = found(alice)
        assert result.reason(bill) is None  # detected regular run
        assert result.reason(phone) is None  # a recurring expense in the plan

    def test_the_users_choice_still_wins(self, alice, visa):
        trip(alice)
        kept = spend(alice, visa, "Hotel", "600.00", date(2026, 9, 11), one_off="no")
        marked = spend(alice, visa, "Gift", "20.00", date(2026, 9, 12), one_off="yes")
        result = found(alice)
        assert result.reason(kept) is None and kept in result.kept_in
        assert result.reason(marked).kind == USER
        # Marked by the user, but still counted under the trip that holds it.
        assert result.trip_totals(Trip.objects.get()).count == 1

    def test_a_large_purchase_in_a_trip_reads_as_the_trip(self, alice, visa):
        travel = Category.objects.get(user=alice, name="Travel")
        for i in range(5):
            spend(alice, visa, f"Shop {i}", "100.00", date(2026, 8, 1) + timedelta(weeks=i), travel)
        flight = spend(alice, visa, "Air Canada", "400.00", date(2026, 9, 10), travel)
        assert found(alice).reason(flight).kind == LARGE
        montreal = trip(alice)
        assert found(alice).reason(flight).kind == TRIP
        # Deleting the trip puts the automatic rule back.
        services.delete_trip(Actor.for_user(alice), montreal)
        assert found(alice).reason(flight).kind == LARGE

    def test_overlapping_trips_give_a_day_to_the_earlier_one(self, alice, visa):
        trip(alice, name="Montreal", start=date(2026, 9, 10), end=date(2026, 9, 14))
        trip(alice, name="Quebec", start=date(2026, 9, 13), end=date(2026, 9, 18))
        shared = spend(alice, visa, "Train", "40.00", date(2026, 9, 13))
        later = spend(alice, visa, "Hotel", "200.00", date(2026, 9, 16))
        result = found(alice)
        assert str(result.reason(shared)) == "In trip: Montreal"
        assert str(result.reason(later)) == "In trip: Quebec"

    def test_totals_list_the_trips_and_count_the_rest(self, alice, visa):
        travel = Category.objects.get(user=alice, name="Travel")
        for i in range(5):
            spend(alice, visa, f"Shop {i}", "100.00", date(2026, 8, 1) + timedelta(weeks=i), travel)
        spend(alice, visa, "Laptop", "900.00", date(2026, 10, 2), travel)
        montreal = trip(alice)
        spend(alice, visa, "Taxi", "30.00", date(2026, 9, 10))
        spend(alice, visa, "Hotel", "450.00", date(2026, 9, 11))
        totals = found(alice).totals()
        assert totals.amount == Decimal("1380.00") and totals.count == 3
        assert [t.pk for t in totals.trips] == [montreal.pk]
        assert totals.others == 1
        trip_totals = found(alice).trip_totals(montreal)
        assert trip_totals.amount == Decimal("480.00") and trip_totals.count == 2
        # A span outside the trip has no trips.
        assert found(alice).totals(date(2026, 10, 1), TODAY).trips == ()

    def test_only_request_users_trips_count(self, alice, bob, visa):
        trip(bob)
        row = spend(alice, visa, "Taxi", "30.00", date(2026, 9, 11))
        assert found(alice).reason(row) is None
        assert found(alice).trips == []


class TestPages:
    def test_add_edit_and_delete(self, client, alice):
        client.force_login(alice)
        assert client.get(reverse("trip_list")).status_code == 200
        assert "No trips yet" in client.get(reverse("trip_list")).content.decode()
        response = client.post(
            reverse("trip_create"),
            {"name": "Montreal", "start_date": "2026-09-10", "end_date": "2026-09-14"},
        )
        assert response.url == reverse("trip_list")
        row = Trip.objects.get(user=alice)
        assert row.name == "Montreal" and row.days == 5

        url = reverse("trip_update", args=[row.pk])
        assert "Edit Montreal" in client.get(url).content.decode()
        response = client.post(
            url, {"name": "Montréal", "start_date": "2026-09-10", "end_date": "2026-12-31"}
        )
        assert response.status_code == 200
        assert "at most 90 days" in response.content.decode()
        client.post(url, {"name": "Montréal", "start_date": "2026-09-10", "end_date": "2026-09-15"})
        row.refresh_from_db()
        assert row.name == "Montréal" and row.days == 6

        delete = reverse("trip_delete", args=[row.pk])
        assert "Only the trip goes" in client.get(delete).content.decode()
        assert client.post(delete).url == reverse("trip_list")
        assert not Trip.objects.exists()

    def test_the_list_shows_what_each_trip_leaves_out(self, client, alice, visa):
        trip(alice)
        spend(alice, visa, "Taxi", "30.00", date(2026, 9, 10))
        spend(alice, visa, "Hotel", "450.00", date(2026, 9, 11))
        client.force_login(alice)
        html = client.get(reverse("trip_list")).content.decode()
        assert "Montreal" in html and "$480.00" in html and "2 expenses" in html
        assert 'href="/planning/trips/"' in html  # in the sidebar

    def test_the_list_only_shows_request_users_trips(self, client, alice, bob):
        trip(alice, name="Alice's secret trip")
        client.force_login(bob)
        html = client.get(reverse("trip_list")).content.decode()
        assert "secret trip" not in html and "No trips yet" in html

    def test_the_one_off_page_shows_trips_and_the_reason(self, client, alice, visa, monkeypatch):
        monkeypatch.setattr("django.utils.timezone.localdate", lambda *a: TODAY)
        trip(alice)
        spend(alice, visa, "Taxi", "30.00", date(2026, 9, 10))
        client.force_login(alice)
        html = client.get(reverse("one_off_list")).content.decode()
        assert "In trip: Montreal" in html
        assert "Manage trips" in html and "30.00 CAD" in html
        listing = client.get(reverse("transaction_list")).content.decode()
        assert "One-off · trip" in listing

    def test_the_one_off_page_invites_a_trip_when_there_is_none(self, client, alice):
        client.force_login(alice)
        html = client.get(reverse("one_off_list")).content.decode()
        assert "Add a trip" in html
