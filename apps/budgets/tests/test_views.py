from datetime import date
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from apps.budgets.models import Budget
from apps.transactions.models import Category


def test_overview_shows_my_budgets_and_progress(client, alice, bob, dining, spend):
    Budget.objects.create(
        user=alice, category=dining, amount="250.00", period="weekly", start_date=date(2026, 10, 1)
    )
    bob_dining = Category.objects.get(user=bob, name="Dining")
    Budget.objects.create(user=bob, category=bob_dining, amount="999.00")
    spend(dining, "180.00", day=date(2026, 10, 20))
    client.force_login(alice)

    page = client.get(reverse("budget_list") + "?view=weekly&date=2026-10-21").content.decode()
    assert "Oct 19 – 25, 2026" in page
    assert "$180.00 of $250.00" in page and "$70.00 left" in page
    assert (
        '<meter min="0" max="250.00" low="200.00" high="249.99" optimum="0" value="180.00">' in page
    )
    assert "999.00" not in page
    assert "category=" + str(dining.pk) in page and "start=2026-10-19" in page
    assert "date=2026-10-12" in page and "date=2026-10-26" in page  # previous and next weeks


def test_overview_converts_and_flags_over_budget(client, alice, dining, spend):
    Budget.objects.create(
        user=alice, category=dining, amount="300.00", period="monthly", start_date=date(2026, 10, 1)
    )
    spend(dining, "80", day=date(2026, 10, 20))
    client.force_login(alice)
    page = client.get(reverse("budget_list") + "?view=weekly&date=2026-10-21").content.decode()
    assert "of ≈$69.04" in page and "300.00 monthly" in page
    assert "Over by $10.96" in page


def test_overview_defaults_to_this_month(client, alice):
    client.force_login(alice)
    response = client.get(reverse("budget_list") + "?view=bogus&date=nope")
    assert response.status_code == 200
    assert f"{timezone.localdate():%B %Y}" in response.content.decode()
    assert "No budgets yet" in response.content.decode()


def test_overview_mentions_usd_rows_without_a_rate(client, alice, dining, spend, valet_down):
    from apps.banking.models import Account

    usd = Account.objects.create(user=alice, name="US", type="chequing", currency="USD")
    spend(dining, "5", day=date(2026, 10, 2), account=usd)
    client.force_login(alice)
    page = client.get(reverse("budget_list") + "?date=2026-10-02").content.decode()
    assert (
        "1 USD expense transaction in this period has no exchange rate yet and is left out" in page
    )


def test_overview_requires_login(client):
    assert client.get(reverse("budget_list")).status_code == 302


def test_create_budget(client, alice, dining):
    client.force_login(alice)
    response = client.post(
        reverse("budget_create"),
        {"category": dining.pk, "amount": "250", "period": "weekly", "start_date": "2026-10-01"},
    )
    assert response.status_code == 302 and response.url.endswith("?view=weekly")
    budget = Budget.objects.get(user=alice)
    assert (budget.category, budget.amount) == (dining, Decimal("250.00"))


def test_create_form_lists_my_active_expense_categories(client, alice, bob, dining):
    archived = Category.objects.create(user=alice, name="Old stuff", archived=True)
    client.force_login(alice)
    page = client.get(reverse("budget_create")).content.decode()
    assert "Dining" in page and "Old stuff" not in page and ">Pay<" not in page
    bob_dining = Category.objects.get(user=bob, name="Dining")
    for category in (bob_dining, archived):
        response = client.post(
            reverse("budget_create"),
            {"category": category.pk, "amount": "1", "period": "daily", "start_date": "2026-10-01"},
        )
        assert response.status_code == 200
    assert not Budget.objects.exists()


def test_create_duplicate_shows_an_error(client, alice, dining):
    Budget.objects.create(user=alice, category=dining, amount="1")
    client.force_login(alice)
    response = client.post(
        reverse("budget_create"),
        {"category": dining.pk, "amount": "2", "period": "daily", "start_date": "2026-10-01"},
    )
    page = response.content.decode()
    assert "already has a budget" in page
    assert reverse("budget_update", args=[Budget.objects.get().pk]) in page
    assert Budget.objects.count() == 1


def test_edit_keeps_an_archived_category(client, alice, dining):
    budget = Budget.objects.create(user=alice, category=dining, amount="1")
    dining.archived = True
    dining.save()
    client.force_login(alice)
    response = client.post(
        reverse("budget_update", args=[budget.pk]),
        {"category": dining.pk, "amount": "75", "period": "monthly", "start_date": "2026-10-01"},
    )
    assert response.status_code == 302
    budget.refresh_from_db()
    assert budget.amount == Decimal("75.00")
    page = client.get(reverse("budget_list") + "?date=2026-10-05").content.decode()
    assert "(archived)" in page


def test_delete_confirms_then_deletes(client, alice, dining):
    budget = Budget.objects.create(user=alice, category=dining, amount="40")
    client.force_login(alice)
    url = reverse("budget_delete", args=[budget.pk])
    assert "Delete the Dining budget?" in client.get(url).content.decode()
    assert client.post(url).status_code == 302
    assert not Budget.objects.exists()


def test_a_budget_starting_decades_away_is_refused(client, alice):
    client.force_login(alice)
    dining = Category.objects.get(user=alice, name="Dining")
    data = {"category": dining.pk, "amount": "250", "period": "weekly", "start_date": "2090-01-01"}
    page = client.post(reverse("budget_create"), data).content.decode()
    assert "years from now. Check the year." in page
    assert not Budget.objects.exists()
