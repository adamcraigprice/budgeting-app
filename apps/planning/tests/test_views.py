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
    # $20,000 gross in 2026 nets $18,588.75 (test_netpay.py), so $5,000 nets $4,647.19.
    assert "$4,647.19" in page and "$3,852.19" in page  # income, left over
    assert "counted as an estimated $4,647.19 after tax" in page
    assert "September 2027" in page  # 12 months of cash flow
    # 2027 ($60,000, 2026 rates) nets $47,339.75: $3,944.98 a month.
    assert "$39,906.39" in page  # running total: 3 x 4,647.19 + 9 x 3,944.98 - 12 x 795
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


def test_net_pay_page_shows_my_estimate_and_tuition(client, alice, bob):
    from apps.planning.models import TuitionYear

    IncomePeriod.objects.create(
        user=alice, label="Co-op", amount="20000", basis="gross", frequency="once",
        start_date="2026-05-01",
    )  # fmt: skip
    IncomePeriod.objects.create(user=alice, label="Allowance", amount="50", basis="net")
    TuitionYear.objects.create(user=alice, year=2025, tuition="1234")
    IncomePeriod.objects.create(
        user=bob, label="Bob's secret job", amount="1", basis="gross", start_date="2026-01-01"
    )
    TuitionYear.objects.create(user=bob, year=2026, tuition="9876")
    client.force_login(alice)
    page = client.get(reverse("net_pay") + "?year=2026").content.decode()
    assert "Net pay estimate" in page and "isn't tax advice" in page
    assert "Co-op" in page and "Allowance" not in page
    # $20,000 with $1,234 of tuition carried in from 2025: federal tax 103.50 is cleared.
    assert "$20,000.00" in page and "$18,692.25" in page
    assert "$1,234.00 available" in page
    assert "Bob" not in page and "9,876" not in page
    assert "year=2025" in page and "year=2027" in page


def test_net_pay_try_an_amount_and_other_years(client, alice):
    client.force_login(alice)
    page = client.get(reverse("net_pay") + "?year=2026&gross=60000").content.decode()
    assert "$47,339.75" in page and "No before-tax income is planned for 2026" in page
    page = client.get(reverse("net_pay") + "?year=2031").content.decode()
    assert "uses 2026 rates" in page
    page = client.get(reverse("net_pay") + "?year=nope&gross=-5").content.decode()
    assert f"<h2>{timezone.localdate().year}</h2>" in page and "Estimated net pay" not in page


def test_tuition_create_edit_delete(client, alice):
    from apps.planning.models import TuitionYear

    client.force_login(alice)
    assert client.get(reverse("tuition_create")).status_code == 200
    response = client.post(reverse("tuition_create"), {"year": "2026", "tuition": "6000.00"})
    assert response.status_code == 302 and response.url == reverse("net_pay")
    tuition = TuitionYear.objects.get(user=alice)
    duplicate = client.post(reverse("tuition_create"), {"year": "2026", "tuition": "1"})
    assert "already have tuition for this year" in duplicate.content.decode()
    client.post(
        reverse("tuition_update", args=[tuition.pk]),
        {"year": "2026", "tuition": "6500.00", "carried_forward": "100.00"},
    )
    tuition.refresh_from_db()
    assert (tuition.tuition, tuition.carried_forward) == (Decimal("6500.00"), Decimal("100.00"))
    assert (
        "Delete tuition 2026?"
        in client.get(reverse("tuition_delete", args=[tuition.pk])).content.decode()
    )
    client.post(reverse("tuition_delete", args=[tuition.pk]))
    assert not TuitionYear.objects.exists()
