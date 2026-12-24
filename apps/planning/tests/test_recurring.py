"""Recurring charge detection and the subscription audit (planning/recurring.py), its services
and the Bills page. Today is 26 Oct 2026 unless a test says otherwise."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.banking.models import Account
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.planning import recurring, services
from apps.planning.models import ExpenseSource, RecurringDismissal, RecurringExpense
from apps.planning.schedule import Frequency, dates_between, interval_days, next_date
from apps.transactions.models import Category

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 26)


def account(user, name="Visa", currency="CAD", type="credit_card"):
    return Account.objects.create(user=user, name=name, type=type, currency=currency)


def category(user, name):
    return Category.objects.get(user=user, name=name)


def charge(user, where, merchant, amount, day, cat=None, kind="expense"):
    from apps.transactions.models import Transaction

    return Transaction.objects.create(
        user=user,
        account=where,
        date=day,
        amount=Decimal(amount),
        currency=where.currency,
        merchant_name=merchant,
        category=cat,
        kind=kind,
    )


def monthly(user, where, merchant, amounts, last=date(2026, 10, 3), cat=None):
    """Charges a month apart ending on `last`, oldest first, one per amount."""
    days = [recurring.months_before(last, n) for n in range(len(amounts) - 1, -1, -1)]
    for day, amount in zip(days, amounts, strict=True):
        charge(user, where, merchant, f"-{amount}", day, cat)
    return days


# --- Schedule ---


def test_every_3_months_pays_on_the_start_day():
    days = dates_between(
        Frequency.QUARTERLY, date(2026, 1, 31), None, date(2026, 1, 1), date(2026, 12, 31)
    )
    assert days == [date(2026, 1, 31), date(2026, 4, 30), date(2026, 7, 31), date(2026, 10, 31)]
    assert dates_between(
        Frequency.QUARTERLY, date(2026, 2, 10), date(2026, 8, 9), date(2026, 3, 1), date(2027, 1, 1)
    ) == [date(2026, 5, 10)]


def test_next_date_and_interval():
    assert next_date(Frequency.MONTHLY, date(2026, 1, 31), date(2026, 1, 31)) == date(2026, 2, 28)
    assert next_date(Frequency.WEEKLY, date(2026, 10, 1), date(2026, 10, 1)) == date(2026, 10, 8)
    assert next_date(Frequency.YEARLY, date(2026, 3, 1), date(2026, 3, 1)) == date(2027, 3, 1)
    assert next_date(Frequency.ONCE, date(2026, 3, 1), date(2026, 3, 1)) is None
    assert interval_days(Frequency.WEEKLY) == 7
    assert interval_days(Frequency.MONTHLY) == Decimal(365) / 12


def test_months_before_keeps_the_day_or_the_month_end():
    assert recurring.months_before(date(2026, 10, 26), 13) == date(2025, 9, 26)
    assert recurring.months_before(date(2026, 3, 31), 1) == date(2026, 2, 28)
    assert recurring.months_before(date(2026, 1, 15), 1) == date(2025, 12, 15)


@pytest.mark.parametrize(
    "frequency, monthly, yearly",
    [
        ("weekly", "43.29", "519.48"),  # 9.99 x 52 / 12
        ("biweekly", "21.65", "259.74"),
        ("semimonthly", "19.98", "239.76"),
        ("monthly", "9.99", "119.88"),
        ("quarterly", "3.33", "39.96"),
        ("yearly", "0.83", "9.99"),
        ("once", "0.00", "0.00"),
    ],
)
def test_monthly_and_yearly_equivalents(frequency, monthly, yearly):
    amount = Decimal("9.99")
    assert recurring.monthly_equivalent(amount, frequency) == Decimal(monthly)
    assert recurring.yearly_equivalent(amount, frequency) == Decimal(yearly)


# --- Detection ---


def test_detects_a_monthly_subscription(alice):
    visa = account(alice)
    subs = category(alice, "Subscriptions")
    monthly(alice, visa, "Netflix", ["16.99", "16.99", "16.99", "18.99"], cat=subs)
    result = recurring.audit(alice, TODAY)
    [found] = result.candidates
    assert found.merchant_key == "netflix" and found.merchant_name == "Netflix"
    assert found.frequency == Frequency.MONTHLY
    assert found.amount == Decimal("18.99") and found.monthly == Decimal("18.99")
    assert found.last_date == date(2026, 10, 3) and found.first_date == date(2026, 7, 3)
    assert found.next_date == date(2026, 11, 3)
    assert found.category == subs and found.is_subscription
    change = found.price_change
    assert (change.was, change.now, change.currency, change.is_increase) == (
        Decimal("16.99"),
        Decimal("18.99"),
        "CAD",
        True,
    )
    assert result.detected_subscriptions == [found]


def test_a_subcategory_of_subscriptions_pre_flags_too(alice):
    subs = category(alice, "Subscriptions")
    streaming = Category.objects.create(user=alice, name="Streaming", parent=subs)
    monthly(alice, account(alice), "Crave", ["9.99"] * 3, cat=streaming)
    [found] = recurring.audit(alice, TODAY).candidates
    assert found.is_subscription and found.category == streaming


def test_other_categories_are_not_pre_flagged(alice):
    phone = category(alice, "Phone & internet")
    monthly(alice, account(alice), "Fido", ["55.00"] * 3, cat=phone)
    [found] = recurring.audit(alice, TODAY).candidates
    assert not found.is_subscription and found.category == phone
    assert recurring.audit(alice, TODAY).detected_subscriptions == []


@pytest.mark.parametrize(
    "frequency, step",
    [("weekly", 7), ("biweekly", 14), ("quarterly", 91), ("yearly", 365)],
)
def test_detects_each_cadence(alice, frequency, step):
    visa = account(alice)
    count = 2 if frequency == "yearly" else 3
    for n in range(count):
        charge(alice, visa, "Club", "-20.00", date(2026, 10, 20) - timedelta(days=step * n))
    [found] = recurring.audit(alice, TODAY).candidates
    assert found.frequency == frequency


def test_spacing_at_the_edges_of_a_cadence(alice):
    visa = account(alice)
    for day in (date(2026, 7, 1), date(2026, 7, 29), date(2026, 8, 31)):  # 28 then 33 days
        charge(alice, visa, "Gym", "-40.00", day)
    charge(alice, visa, "Gym", "-40.00", date(2026, 10, 4))  # 34 days: breaks the run
    assert recurring.audit(alice, TODAY).candidates == []


def test_needs_three_charges_or_two_yearly(alice):
    visa = account(alice)
    monthly(alice, visa, "Spotify", ["11.99", "11.99"])
    charge(alice, visa, "Domain", "-20.00", date(2026, 10, 1))
    assert recurring.audit(alice, TODAY).candidates == []


def test_irregular_spacing_is_not_recurring(alice):
    visa = account(alice)
    for day in (date(2026, 8, 1), date(2026, 8, 20), date(2026, 9, 30), date(2026, 10, 10)):
        charge(alice, visa, "Amazon", "-30.00", day)
    assert recurring.audit(alice, TODAY).candidates == []


def test_amounts_must_stay_within_10_percent_or_2_dollars(alice):
    visa = account(alice)
    monthly(alice, visa, "Hydro", ["80.00", "95.00", "80.00"])  # 15 over a median of 80
    monthly(alice, visa, "Icloud", ["1.29", "3.29", "1.29"])  # $2 beats 10% on small ones
    monthly(alice, visa, "Phone", ["100.00", "110.00", "100.00"])  # exactly 10%
    keys = [c.merchant_key for c in recurring.audit(alice, TODAY).candidates]
    assert keys == ["phone", "icloud"]


def test_only_the_latest_regular_run_counts(alice):
    visa = account(alice)
    charge(alice, visa, "Spotify", "-9.99", date(2026, 1, 3))  # months before the run
    monthly(alice, visa, "Spotify", ["11.99"] * 3)
    [found] = recurring.audit(alice, TODAY).candidates
    assert len(found.charges) == 3 and found.first_date == date(2026, 8, 3)


def test_groups_by_merchant_across_accounts(alice):
    visa, chequing = account(alice), account(alice, "Chequing", type="chequing")
    charge(alice, visa, "Netflix", "-16.99", date(2026, 8, 3))
    charge(alice, chequing, "NETFLIX", "-16.99", date(2026, 9, 3))
    charge(alice, visa, "Netflix", "-16.99", date(2026, 10, 3))
    [found] = recurring.audit(alice, TODAY).candidates
    assert len(found.charges) == 3


def test_transfers_income_and_refunds_never_count(alice):
    visa = account(alice)
    transfer = category(alice, "Transfer")
    for n in range(3):
        day = recurring.months_before(date(2026, 10, 1), n)
        charge(alice, visa, "To savings", "-200.00", day, transfer, kind="transfer")
        charge(alice, visa, "Payroll", "2000.00", day, kind="income")
        charge(alice, visa, "Refund shop", "15.00", day)  # money in, kind expense
    assert recurring.audit(alice, TODAY).candidates == []


def test_looks_back_13_months(alice):
    visa = account(alice)
    for day in (date(2025, 9, 25), date(2026, 9, 25)):  # yearly; the first is 13 months + 1 day
        charge(alice, visa, "Insurance", "-300.00", day)
    assert recurring.audit(alice, TODAY).candidates == []
    charge(alice, visa, "Costco", "-120.00", date(2025, 9, 26))
    charge(alice, visa, "Costco", "-120.00", date(2026, 9, 26))
    [found] = recurring.audit(alice, TODAY).candidates
    assert found.merchant_key == "costco" and found.frequency == "yearly"


def test_a_charge_more_than_one_and_a_half_intervals_ago_is_not_offered(alice):
    visa = account(alice)
    monthly(alice, visa, "Old", ["5.00"] * 3, last=date(2026, 9, 10))  # 46 days > 45.6
    monthly(alice, visa, "Recent", ["5.00"] * 3, last=date(2026, 9, 11))  # 45 days
    assert [c.merchant_key for c in recurring.audit(alice, TODAY).candidates] == ["recent"]


def test_usd_charges_count_in_cad_at_their_date_and_price_in_usd(alice, usd_rates):
    usd = account(alice, "US card", currency="USD")
    days = monthly(alice, usd, "Github", ["10.00"] * 3)
    usd_rates({days[0]: "1.30", days[1]: "1.40", days[2]: "1.38"})
    [found] = recurring.audit(alice, TODAY).candidates
    assert found.amount == Decimal("13.80")
    assert found.price_change is None  # the USD price didn't change


def test_usd_charges_with_no_rate_are_left_out_and_counted(alice, valet_down):
    usd = account(alice, "US card", currency="USD")
    monthly(alice, usd, "Github", ["10.00"] * 3)
    result = recurring.audit(alice, TODAY)
    assert result.candidates == [] and result.unconverted == 3


def test_most_common_category_ties_go_to_the_latest(alice):
    visa = account(alice)
    days = monthly(alice, visa, "Club", ["20.00"] * 4)
    from apps.transactions.models import Transaction

    rows = list(Transaction.objects.filter(user=alice).order_by("date"))
    for row, name in zip(rows, ["Health", "Entertainment", "Health", "Entertainment"], strict=True):
        Transaction.objects.filter(pk=row.pk).update(category=category(alice, name))
    [found] = recurring.audit(alice, TODAY).candidates
    assert found.category.name == "Entertainment" and found.last_date == days[-1]


def test_covered_merchants_and_dismissals_are_not_offered(alice):
    visa = account(alice)
    for name in ("Netflix", "Spotify", "Rent", "Gym"):
        monthly(alice, visa, name, ["10.00"] * 3)
    RecurringExpense.objects.create(user=alice, label="TV", merchant="netflix", amount="10")
    RecurringExpense.objects.create(user=alice, label="Rent", amount="10")
    RecurringExpense.objects.create(
        user=alice,
        label="Gym",
        amount="10",
        start_date=date(2025, 1, 1),
        end_date=date(2026, 1, 1),  # ended: doesn't cover
    )
    RecurringDismissal.objects.create(user=alice, merchant_key="spotify", merchant_name="Spotify")
    result = recurring.audit(alice, TODAY)
    assert [c.merchant_key for c in result.candidates] == ["gym"]
    assert [d.merchant_name for d in result.dismissed] == ["Spotify"]


def test_reads_only_my_transactions(alice, bob):
    monthly(bob, account(bob), "Netflix", ["16.99"] * 3)
    RecurringDismissal.objects.create(user=bob, merchant_key="x", merchant_name="X")
    result = recurring.audit(alice, TODAY)
    assert result.candidates == [] and result.dismissed == []


# --- The audit of confirmed items ---


def expense(user, label, amount, frequency="monthly", start=date(2026, 1, 3), **fields):
    return RecurringExpense.objects.create(
        user=user,
        label=label,
        amount=amount,
        frequency=frequency,
        start_date=start,
        **{"is_subscription": True, **fields},
    )


def test_subscription_totals_count_active_subscriptions_as_monthly(alice):
    expense(alice, "Netflix", "18.99")
    expense(alice, "Gym", "10.00", "weekly")
    expense(alice, "Domain", "24.00", "yearly")
    expense(alice, "Storage", "6.00", "quarterly")
    expense(alice, "Rent", "795.00", is_subscription=False)
    expense(alice, "Ended", "5.00", end_date=date(2026, 6, 1))
    expense(alice, "Later", "5.00", start=date(2026, 12, 1))
    expense(alice, "One-off", "50.00", "once", start=date(2026, 10, 1))
    result = recurring.audit(alice, TODAY)
    names = [i.expense.label for i in result.subscriptions]
    assert names == ["Gym", "Netflix", "Domain", "Storage"]  # most per month first
    assert result.monthly_total == Decimal("43.33") + Decimal("18.99") + 2 + 2
    assert result.yearly_total == Decimal("520.00") + Decimal("227.88") + 24 + 24
    assert [i.expense.label for i in result.bills] == ["Rent"]
    assert [i.expense.label for i in result.upcoming_subscriptions] == ["Later"]


def test_a_bill_typed_in_with_its_next_due_date_is_on_the_list(alice):
    expense(alice, "Phone plan", "45.00", start=date(2026, 11, 3), is_subscription=False)
    expense(alice, "Rent", "780.00", start=date(2026, 11, 1), is_subscription=False)
    expense(alice, "Insurance", "1200.00", "yearly", date(2028, 2, 1), is_subscription=False)
    expense(alice, "Old lease", "700.00", end_date=date(2026, 6, 1), is_subscription=False)
    result = recurring.audit(alice, TODAY)
    assert result.items == []
    assert [(i.expense.label, i.next_date) for i in result.bills] == [
        ("Rent", date(2026, 11, 1)),
        ("Insurance", date(2028, 2, 1)),
        ("Phone plan", date(2026, 11, 3)),
    ]
    assert result.bills_total == Decimal("925.00") and result.bills_starting_later == 3
    assert result.next_bill.expense.label == "Rent"


def test_an_item_shows_its_charges_next_payment_and_price_change(alice):
    visa = account(alice)
    monthly(alice, visa, "Netflix", ["16.99", "16.99", "18.99"])
    expense(alice, "TV", "18.99", merchant="Netflix", start=date(2026, 10, 3))
    [item] = recurring.audit(alice, TODAY).subscriptions
    assert item.last_charge.date == date(2026, 10, 3)
    assert item.last_charge.amount == Decimal("18.99")
    assert item.next_date == date(2026, 11, 3)
    assert item.price_change.was == Decimal("16.99")
    assert not item.quiet


def test_matches_by_label_when_there_is_no_merchant(alice):
    monthly(alice, account(alice), "Spotify", ["11.99"] * 3)
    expense(alice, "spotify", "11.99")
    [item] = recurring.audit(alice, TODAY).subscriptions
    assert len(item.charges) == 3


def test_the_merchants_charges_come_before_the_labels(alice):
    """An older place's charges are named "Rent"; the bill's own are its merchant's."""
    chequing = account(alice, "Chequing", type="chequing")
    monthly(alice, chequing, "Rent", ["1250.00"] * 3, last=date(2026, 8, 1))
    monthly(alice, chequing, "Northdale Student Rentals", ["780.00"] * 2, last=date(2026, 10, 1))
    rent = expense(
        alice, "Rent", "780.00", merchant="Northdale Student Rentals", is_subscription=False
    )
    assert recurring.expense_keys(rent) == ("northdale student rentals", "rent")
    [item] = recurring.audit(alice, TODAY).bills
    assert (item.last_charge.date, item.last_charge.amount) == (date(2026, 10, 1), 780)
    assert recurring.audit(alice, TODAY).candidates == []  # neither is offered again


def test_no_charge_lately_flags_quiet_subscriptions(alice):
    visa = account(alice)
    monthly(alice, visa, "Crave", ["9.99"] * 3, last=date(2026, 9, 10))  # 46 days ago
    expense(alice, "Crave", "9.99", start=date(2026, 3, 10))
    expense(alice, "Disney", "12.99", start=date(2026, 1, 1))  # no charges at all
    expense(alice, "New one", "5.00", start=date(2026, 10, 1))  # too new to tell
    expense(alice, "Rent", "795.00", is_subscription=False, start=date(2026, 1, 1))
    items = {i.expense.label: i for i in recurring.audit(alice, TODAY).items}
    assert items["Crave"].quiet and items["Disney"].quiet
    assert not items["New one"].quiet and not items["Rent"].quiet


# --- Services ---


def test_confirm_makes_a_detected_recurring_expense(alice):
    visa = account(alice)
    subs = category(alice, "Subscriptions")
    monthly(alice, visa, "Netflix", ["16.99", "16.99", "18.99"], cat=subs)
    candidate = recurring.audit(alice, TODAY).candidates[0]
    made = services.confirm_detected(Actor.for_user(alice), candidate, is_subscription=False)
    made.refresh_from_db()
    assert (made.label, made.merchant, made.amount) == ("Netflix", "Netflix", Decimal("18.99"))
    assert made.frequency == "monthly" and made.start_date == date(2026, 10, 3)
    assert made.end_date is None and made.category == subs
    assert made.source == ExpenseSource.DETECTED and made.is_subscription is False
    event = AuditEvent.objects.get(object_id=str(made.pk))
    assert event.action == "create" and "Netflix" not in str(event.changes)
    after = recurring.audit(alice, TODAY)
    assert after.candidates == [] and len(after.items) == 1  # now covered


def test_dismiss_and_restore(alice):
    monthly(alice, account(alice), "Spotify", ["11.99"] * 3)
    actor = Actor.for_user(alice)
    dismissal = services.dismiss_detected(actor, recurring.audit(alice, TODAY).candidates[0])
    assert dismissal.merchant_key == "spotify" and recurring.audit(alice, TODAY).candidates == []
    services.restore_dismissed(actor, dismissal)
    assert len(recurring.audit(alice, TODAY).candidates) == 1


# --- Pages ---


@pytest.fixture
def today(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *a: TODAY)
    return TODAY


def test_page_lists_subscriptions_and_candidates(client, alice, bob, today):
    visa = account(alice)
    subs = category(alice, "Subscriptions")
    monthly(alice, visa, "Netflix", ["16.99", "16.99", "18.99"], cat=subs)
    monthly(alice, visa, "Fido", ["55.00"] * 3)
    expense(alice, "Crave", "9.99", start=date(2026, 1, 1))
    expense(alice, "Rent", "795.00", is_subscription=False)
    monthly(bob, account(bob), "Bob's secret club", ["1.00"] * 3)
    client.force_login(alice)
    page = client.get(reverse("recurring")).content.decode()
    assert "1 totaling $9.99/mo" in page and "$119.88 a year" in page
    assert "1 more detected, not yet confirmed" in page
    assert "Netflix" in page and "was $16.99, now $18.99" in page and "Fido" in page
    assert "No charge lately" in page and "Rent" in page
    assert "secret club" not in page
    assert 'aria-current="page">Bills</a>' in page and "<h1>Bills</h1>" in page


def test_confirm_from_the_page(client, alice, today):
    subs = category(alice, "Subscriptions")
    monthly(alice, account(alice), "Netflix", ["18.99"] * 3, cat=subs)
    client.force_login(alice)
    response = client.post(
        reverse("recurring_confirm"), {"merchant_key": "netflix", "is_subscription": "1"}
    )
    assert response.status_code == 302
    made = RecurringExpense.objects.get(user=alice)
    assert made.is_subscription and made.source == "detected"
    page = client.get(reverse("recurring")).content.decode()
    assert "Added Netflix to your plan: $18.99 monthly from Oct 3, 2026." in page
    assert "1 totaling $18.99/mo" in page


def test_confirm_can_untick_subscription(client, alice, today):
    monthly(alice, account(alice), "Netflix", ["18.99"] * 3, cat=category(alice, "Subscriptions"))
    client.force_login(alice)
    client.post(reverse("recurring_confirm"), {"merchant_key": "netflix"})
    assert not RecurringExpense.objects.get(user=alice).is_subscription


def test_confirm_refuses_a_merchant_not_on_offer(client, alice, bob, today):
    monthly(bob, account(bob), "Netflix", ["18.99"] * 3)
    client.force_login(alice)
    response = client.post(reverse("recurring_confirm"), {"merchant_key": "netflix"}, follow=True)
    assert "isn&#x27;t on offer any more" in response.content.decode()
    assert not RecurringExpense.objects.exists()
    assert client.get(reverse("recurring_confirm")).status_code == 405


def test_dismiss_and_restore_from_the_page(client, alice, today):
    monthly(alice, account(alice), "Spotify", ["11.99"] * 3)
    client.force_login(alice)
    client.post(reverse("recurring_dismiss"), {"merchant_key": "spotify"})
    dismissal = RecurringDismissal.objects.get(user=alice)
    page = client.get(reverse("recurring")).content.decode()
    assert "Dismissed Spotify." in page and "Dismissed (1)" in page
    url = reverse("recurring_restore", kwargs={"pk": dismissal.pk})
    assert "Offer Spotify again?" in client.get(url).content.decode()
    client.post(url)
    assert not RecurringDismissal.objects.exists()
    assert "Nothing new detected" not in client.get(reverse("recurring")).content.decode()


def test_empty_page(client, alice, today):
    client.force_login(alice)
    page = client.get(reverse("recurring")).content.decode()
    assert "No regular bills yet" in page and "No subscriptions yet" in page
    assert "Nothing new detected" in page and "totaling" not in page


def test_adding_a_bill_from_the_page_comes_back_to_it(client, alice, today):
    client.force_login(alice)
    url = reverse("expense_create") + "?from=bills"
    assert f'href="{url}"' in client.get(reverse("recurring")).content.decode()
    form = client.get(url).content.decode()
    assert f'<a href="{reverse("recurring")}">← Bills</a>' in form
    data = {
        "label": "Rent",
        "amount": "780.00",
        "frequency": "monthly",
        "start_date": "2026-11-01",
    }
    response = client.post(url, data)
    assert response.url == reverse("recurring")
    page = client.get(response.url).content.decode()
    assert "Saved Rent." in page and "1 totaling $780.00/mo" in page
    assert "Rent, Nov 1, 2026" in page and "Starts then" in page
    rent = RecurringExpense.objects.get(user=alice)
    # A one-off isn't a bill that comes back, so it shows where it's listed. So does the plan's.
    assert client.post(url, data | {"frequency": "once"}).url == reverse("plan_items")
    assert client.post(reverse("expense_create"), data).url == reverse("plan_items")
    edit = reverse("expense_update", kwargs={"pk": rent.pk}) + "?from=bills"
    delete = reverse("expense_delete", kwargs={"pk": rent.pk}) + "?from=bills"
    assert f'href="{edit}"' in page and f'href="{delete}"' in client.get(edit).content.decode()
    assert client.post(delete).url == reverse("recurring")


def test_home_lists_detected_subscriptions(client, alice, today):
    monthly(alice, account(alice), "Netflix", ["18.99"] * 3, cat=category(alice, "Subscriptions"))
    expense(alice, "Crave", "9.99", start=date(2026, 1, 1))
    client.force_login(alice)
    page = client.get(reverse("home")).content.decode()
    assert "1 subscription detected, not yet confirmed." in page
    assert f'href="{reverse("recurring")}#detected"' in page


def test_home_has_no_subscriptions_line_with_nothing_detected(client, alice, today):
    expense(alice, "Crave", "9.99", start=date(2026, 1, 1))
    client.force_login(alice)
    assert 'data-need="subscriptions"' not in client.get(reverse("home")).content.decode()
