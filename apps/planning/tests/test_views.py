from datetime import date
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from apps.planning.models import IncomePeriod, RecurringExpense
from apps.transactions.models import Category


def test_plan_shows_my_month_and_cash_flow(client, alice, bob):
    IncomePeriod.objects.create(
        user=alice, label="Co-op", amount="5000", basis="gross", start_date="2026-09-01"
    )
    RecurringExpense.objects.create(user=alice, label="Rent", amount="795", start_date="2026-09-01")
    IncomePeriod.objects.create(user=bob, label="Bob's secret job", amount="1")
    client.force_login(alice)
    page = client.get(reverse("plan") + "?month=2026-10").content.decode()
    assert "October 2026" in page and "Co-op" in page and "Rent" in page
    assert "$4,205.00" in page  # left over
    assert "before tax and counted as is" in page
    assert "September 2027" in page  # 12 months of cash flow
    assert "$50,460.00" in page  # running total after 12 months
    assert "Bob&#x27;s secret job" not in page and "Bob's secret job" not in page
    assert "month=2026-09" in page and "month=2026-11" in page


def test_plan_shows_a_shortfall(client, alice):
    RecurringExpense.objects.create(user=alice, label="Tuition", amount="3000", frequency="once")
    client.force_login(alice)
    page = client.get(reverse("plan")).content.decode()
    assert "Short by" in page and "−$3,000.00" in page


def test_plan_defaults_to_this_month_and_is_empty(client, alice):
    client.force_login(alice)
    page = client.get(reverse("plan") + "?month=nope").content.decode()
    assert f"{timezone.localdate():%B %Y}" in page and "Nothing planned yet" in page


def test_items_lists_ended_ones(client, alice, bob):
    IncomePeriod.objects.create(
        user=alice, label="Summer job", amount="1", start_date="2025-05-01", end_date="2025-08-31"
    )
    RecurringExpense.objects.create(user=bob, label="Bob's rent", amount="1")
    client.force_login(alice)
    page = client.get(reverse("plan_items")).content.decode()
    assert "Summer job" in page and "(ended)" in page and "Bob" not in page


def test_create_income(client, alice):
    client.force_login(alice)
    response = client.post(
        reverse("income_create"),
        {
            "label": "Co-op",
            "kind": "coop",
            "amount": "10000",
            "basis": "gross",
            "frequency": "monthly",
            "start_date": "2027-01-01",
            "end_date": "2027-04-30",
        },
    )
    assert response.status_code == 302
    income = IncomePeriod.objects.get(user=alice)
    assert (income.amount, income.end_date, income.source) == (
        Decimal("10000.00"),
        date(2027, 4, 30),
        "user",
    )


def test_create_income_shows_errors(client, alice):
    client.force_login(alice)
    response = client.post(
        reverse("income_create"),
        {
            "label": "Co-op",
            "kind": "coop",
            "amount": "1",
            "basis": "net",
            "frequency": "monthly",
            "start_date": "2027-01-01",
            "end_date": "2026-01-01",
        },
    )
    assert "can&#x27;t be before the start date" in response.content.decode()
    assert not IncomePeriod.objects.exists()


def test_create_expense_lists_only_my_expense_categories(client, alice, bob):
    client.force_login(alice)
    page = client.get(reverse("expense_create")).content.decode()
    assert "Rent" in page and ">Pay<" not in page
    bobs = Category.objects.get(user=bob, name="Rent")
    data = {"label": "Rent", "amount": "795", "frequency": "monthly", "start_date": "2026-10-01"}
    assert client.post(reverse("expense_create"), {**data, "category": bobs.pk}).status_code == 200
    mine = Category.objects.get(user=alice, name="Rent")
    assert client.post(reverse("expense_create"), {**data, "category": mine.pk}).status_code == 302
    assert RecurringExpense.objects.get().category == mine


def test_edit_and_delete_expense(client, alice):
    expense = RecurringExpense.objects.create(user=alice, label="Phone", amount="40")
    client.force_login(alice)
    response = client.post(
        reverse("expense_update", args=[expense.pk]),
        {"label": "Phone", "amount": "45", "frequency": "monthly", "start_date": "2026-10-01"},
    )
    assert response.status_code == 302
    expense.refresh_from_db()
    assert expense.amount == Decimal("45.00")
    url = reverse("expense_delete", args=[expense.pk])
    assert "Delete Phone?" in client.get(url).content.decode()
    assert client.post(url).status_code == 302
    assert not RecurringExpense.objects.exists()


def test_plan_requires_login(client):
    assert client.get(reverse("plan")).status_code == 302
