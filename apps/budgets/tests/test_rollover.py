from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.budgets import rollover, services, summary, tighten
from apps.budgets.cron import settle_rollovers
from apps.budgets.models import Budget, RolloverEntry
from apps.budgets.periods import Period, Span
from apps.core.audit import Actor
from apps.insights import cards
from apps.transactions import services as transaction_services
from apps.transactions.models import Category

TODAY = date(2026, 10, 15)  # a Thursday; October has 17 days left, today included
SEP, AUG = date(2026, 9, 1), date(2026, 8, 1)


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args: TODAY)


def budget_for(user, category, mode, since, amount="300.00", period="monthly"):
    return Budget.objects.create(
        user=user,
        category=category,
        amount=amount,
        period=period,
        start_date=date(2026, 1, 1),
        rollover_mode=mode,
        rollover_since=since,
    )


def settle(user):
    return rollover.settle(Actor.system(), user)


def entry(budget, start):
    return RolloverEntry.objects.get(budget=budget, period_start=start)


def safe_row(user, budget):
    return next(row for row in rollover.today_for(user).rows if row.budget == budget)


def test_overspend_carries_into_the_next_period(alice, dining, spend):
    budget = budget_for(alice, dining, "carry_forward", SEP)
    spend(dining, "340", day=date(2026, 9, 10))
    spend(dining, "60", day=date(2026, 10, 2))
    assert settle(alice) == 1
    sep = entry(budget, SEP)
    assert (sep.budgeted, sep.spent, sep.carried_out) == (Decimal("300"), Decimal("340"), -40)
    row = safe_row(alice, budget)
    assert (row.carried_in, row.available, row.left) == (-40, Decimal("260"), Decimal("200"))
    assert row.days_left == 17
    assert row.per_day == Decimal("11.76")  # 200 / 17, rounded down
    assert settle(alice) == 0  # idempotent


def test_leftover_adds_and_a_deficit_keeps_carrying_past_zero(alice, dining, spend):
    budget = budget_for(alice, dining, "carry_forward", AUG)
    spend(dining, "700", day=date(2026, 8, 10))  # 400 over
    settle(alice)
    assert entry(budget, AUG).carried_out == Decimal("-400")
    sep = entry(budget, SEP)
    assert sep.carried_in == Decimal("-400") and sep.carried_out == Decimal("-100")
    row = safe_row(alice, budget)
    assert row.available == Decimal("200") and row.carried_in == Decimal("-100")
    assert row.overspend_carried == Decimal("100")

    spend(dining, "50", day=date(2026, 7, 31))  # before the run: not counted
    other = Category.objects.get(user=alice, name="Groceries")
    leftover = budget_for(alice, other, "carry_forward", SEP)
    spend(other, "200", day=date(2026, 9, 3))
    assert safe_row(alice, leftover).available == Decimal("400")  # 300 + 100 left in September


def test_a_period_with_nothing_to_spend_is_zero_per_day(alice, dining, spend):
    budget = budget_for(alice, dining, "carry_forward", SEP)
    spend(dining, "900", day=date(2026, 9, 10))
    row = safe_row(alice, budget)
    assert row.available == 0 and row.per_day == 0


def test_to_savings_tallies_leftover_and_absorbs_overspend(alice, dining, spend):
    budget = budget_for(alice, dining, "to_savings", AUG)
    spend(dining, "400", day=date(2026, 8, 10))  # over: absorbed
    spend(dining, "215", day=date(2026, 9, 10))  # 85 left
    settle(alice)
    assert entry(budget, AUG).set_aside == 0 and entry(budget, AUG).carried_out == 0
    assert entry(budget, SEP).set_aside == Decimal("85") and entry(budget, SEP).carried_in == 0
    today = rollover.today_for(alice)
    [tally] = today.set_aside
    assert tally.last.span.start == SEP and tally.total == Decimal("85")
    assert today.last_set_aside == Decimal("85")
    assert safe_row(alice, budget).available == Decimal("300")  # no carry


def test_rollover_is_never_backdated(alice, dining, spend):
    budget = services.create_budget(
        Actor.for_user(alice),
        category=dining,
        amount=Decimal("300"),
        start_date=date(2026, 1, 1),
        rollover_mode="carry_forward",
    )
    assert budget.rollover_since == date(2026, 10, 1)
    spend(dining, "100", day=date(2026, 9, 10))
    assert settle(alice) == 0
    assert safe_row(alice, budget).carried_in == 0
    off = services.create_budget(
        Actor.for_user(alice),
        category=Category.objects.get(user=alice, name="Groceries"),
        amount=Decimal("1"),
    )
    assert off.rollover_since is None and settle(alice) == 0


def test_a_late_transaction_re_settles_that_period_and_later_ones(alice, dining, spend):
    budget = budget_for(alice, dining, "carry_forward", AUG)
    late = spend(dining, "100", day=date(2026, 8, 20))
    settle(alice)
    assert entry(budget, SEP).carried_out == Decimal("500")

    # A Plaid row or import dated in August arrives later.
    spend(dining, "50", day=date(2026, 8, 25))
    budget.refresh_from_db()
    assert budget.resettle_from == date(2026, 8, 25)
    # The pages see it before the cron saves it.
    assert safe_row(alice, budget).carried_in == Decimal("450")
    assert settle_rollovers(alice, None) is None
    assert entry(budget, AUG).spent == Decimal("150")
    assert entry(budget, SEP).carried_in == Decimal("150")
    assert entry(budget, SEP).carried_out == Decimal("450")
    budget.refresh_from_db()
    assert budget.resettle_from is None

    # An edit moving a row out of August, then a delete.
    actor = Actor.for_user(alice)
    transaction_services.update_transaction(actor, late, date=date(2026, 10, 1))
    settle(alice)
    assert entry(budget, AUG).spent == Decimal("50")
    transaction_services.delete_transaction(actor, late)
    settle(alice)
    assert entry(budget, SEP).carried_out == Decimal("550")


def test_edits_that_change_nothing_counted_dont_re_settle(alice, dining, spend):
    budget = budget_for(alice, dining, "carry_forward", SEP)
    row = spend(dining, "10", day=date(2026, 9, 3))
    settle(alice)
    transaction_services.update_transaction(Actor.for_user(alice), row, notes="lunch")
    budget.refresh_from_db()
    assert budget.resettle_from is None


def test_moving_a_category_under_another_re_settles(alice, dining, spend):
    budget = budget_for(alice, dining, "carry_forward", SEP)
    coffee = Category.objects.create(user=alice, name="Coffee")
    spend(coffee, "30", day=date(2026, 9, 3))
    settle(alice)
    assert entry(budget, SEP).spent == 0
    transaction_services.update_category(Actor.for_user(alice), coffee, parent=dining)
    settle(alice)
    assert entry(budget, SEP).spent == Decimal("30")


def test_changing_the_mode_resets_the_carry(alice, dining, spend):
    budget = budget_for(alice, dining, "carry_forward", AUG)
    spend(dining, "100", day=date(2026, 8, 20))
    settle(alice)
    assert safe_row(alice, budget).carried_in == Decimal("500")
    services.update_budget(Actor.for_user(alice), budget, rollover_mode="to_savings")
    assert budget.rollover_since == date(2026, 10, 1)
    assert safe_row(alice, budget).carried_in == 0
    assert RolloverEntry.objects.filter(budget=budget).count() == 2  # history kept
    services.update_budget(Actor.for_user(alice), budget, rollover_mode="none")
    assert budget.rollover_since is None and settle(alice) == 0


def test_a_new_period_length_drops_overlapping_entries(alice, dining, spend):
    budget = budget_for(alice, dining, "carry_forward", date(2026, 9, 14), period="weekly")
    settle(alice)  # the closed weeks of 14, 21 and 28 Sep and 5 Oct
    assert RolloverEntry.objects.filter(budget=budget).count() == 4
    services.update_budget(Actor.for_user(alice), budget, period="monthly")
    kept = RolloverEntry.objects.filter(budget=budget).values_list("period_start", flat=True)
    assert list(kept) == [date(2026, 9, 14), date(2026, 9, 21)]  # 28 Sep runs into October
    assert budget.rollover_since == date(2026, 10, 1)


def test_settled_amount_is_kept_when_the_budget_changes(alice, dining, spend):
    budget = budget_for(alice, dining, "carry_forward", SEP)
    settle(alice)
    services.update_budget(Actor.for_user(alice), budget, amount=Decimal("500"))
    spend(dining, "10", day=date(2026, 9, 9))
    settle(alice)
    assert entry(budget, SEP).budgeted == Decimal("300")
    assert entry(budget, SEP).carried_out == Decimal("290")
    assert safe_row(alice, budget).available == Decimal("790")


def test_headline_counts_each_budget_once_and_daily_budgets(alice, dining, spend):
    coffee = Category.objects.create(user=alice, name="Coffee", parent=dining)
    budget_for(alice, dining, "none", None, amount="170.00")
    budget_for(alice, coffee, "none", None, amount="34.00")
    groceries = Category.objects.get(user=alice, name="Groceries")
    budget_for(alice, groceries, "none", None, amount="20.00", period="daily")
    spend(groceries, "5", day=TODAY)
    today = rollover.today_for(alice)
    per_day = {row.budget.category.name: row.per_day for row in today.rows}
    assert per_day == {"Dining": Decimal("10.00"), "Coffee": Decimal("2.00"), "Groceries": 15}
    assert today.total_per_day == Decimal("25.00")  # Coffee sits inside Dining


def test_other_users_rows_never_count(alice, bob, dining, spend):
    from apps.banking.models import Account
    from apps.transactions.models import Transaction

    budget = budget_for(alice, dining, "carry_forward", SEP)
    account = Account.objects.create(user=bob, name="Bob", type="chequing")
    Transaction.objects.create(
        user=bob,
        account=account,
        date=date(2026, 9, 3),
        amount="-90",
        merchant_name="X",
        category=Category.objects.get(user=bob, name="Dining"),
        kind="expense",
    )
    settle(alice)
    settle(bob)
    assert entry(budget, SEP).spent == 0
    assert not RolloverEntry.objects.filter(user=bob).exists()


def test_budgets_page_and_dashboard_show_safe_to_spend(client, alice, dining, spend):
    budget = budget_for(alice, dining, "to_savings", SEP)
    spend(dining, "215", day=date(2026, 9, 10))
    spend(dining, "30", day=date(2026, 10, 2))
    settle(alice)
    client.force_login(alice)
    page = client.get(reverse("budget_list")).content.decode()
    assert "Safe to spend today" in page and "$15.88" in page  # 270 / 17
    assert "$85.00 to move to savings" in page
    home = client.get(reverse("home")).content.decode()
    assert "Safe to spend today" in home and "$15.88" in home

    response = client.post(
        reverse("budget_update", args=[budget.pk]),
        {
            "category": dining.pk,
            "amount": "300",
            "period": "monthly",
            "start_date": "2026-01-01",
            "rollover_mode": "carry_forward",
        },
    )
    assert response.status_code == 302
    budget.refresh_from_db()
    assert budget.rollover_mode == "carry_forward" and budget.rollover_since == date(2026, 10, 1)


def test_a_period_with_usd_rows_lacking_a_rate_re_settles_once_it_has_one(
    alice, dining, spend, usd_rates, valet_down
):
    from apps.banking.models import Account

    budget = budget_for(alice, dining, "carry_forward", SEP)
    usd = Account.objects.create(user=alice, name="US card", type="credit_card", currency="USD")
    spend(dining, "10", day=date(2026, 9, 9), account=usd)
    settle(alice)
    assert entry(budget, SEP).unconverted == 1 and entry(budget, SEP).spent == 0
    usd_rates({date(2026, 9, 9): "1.4000"})
    settle(alice)
    sep = entry(budget, SEP)
    assert (sep.unconverted, sep.spent, sep.carried_out) == (0, Decimal("14.00"), Decimal("286"))


def test_undoing_an_import_re_settles(alice, dining, spend):
    budget = budget_for(alice, dining, "to_savings", SEP)
    row = spend(dining, "100", day=date(2026, 9, 9))
    settle(alice)
    assert entry(budget, SEP).set_aside == Decimal("200")
    row.delete()  # what undoing a batch does to each of its rows, through services.delete
    settle(alice)
    assert entry(budget, SEP).set_aside == Decimal("300")


def overview_row(user, period, day=TODAY):
    found = summary.overview(user, Span.containing(period, day))
    [row] = found.rows
    return found, row


def test_the_budgets_page_counts_the_carry_as_safe_to_spend_does(client, alice, dining, spend):
    budget = budget_for(alice, dining, "carry_forward", SEP)
    spend(dining, "258.85", day=date(2026, 9, 10))  # $41.15 left over
    spend(dining, "312.33", day=date(2026, 10, 2))
    found, row = overview_row(alice, Period.MONTHLY)
    safe = safe_row(alice, budget)
    assert (row.carried_in, row.available) == (safe.carried_in, safe.available)
    assert row.available == Decimal("341.15")
    assert row.remaining == safe.left == Decimal("28.82") and not row.over
    assert (found.total_budgeted, found.total_available) == (300, Decimal("341.15"))
    assert found.total_remaining == Decimal("28.82")
    assert [c for c in cards.budget_cards(alice, TODAY) if "over budget" in c.title] == []

    client.force_login(alice)
    page = client.get(reverse("budget_list")).content.decode()
    assert "Over by" not in page and "$28.82 left" in page
    assert (
        page.count("incl. $41.15 carried in") == 2
    )  # the row, and how safe to spend is worked out
    assert "plus $41.15 carried in" in page
    assert "$341.15 budgeted ($41.15 carried in)" in client.get(reverse("home")).content.decode()


def test_a_carried_overspend_leaves_nothing_this_week(alice, dining, spend):
    budget_for(alice, dining, "carry_forward", date(2026, 10, 5), "55.00", period="weekly")
    spend(dining, "172.15", day=date(2026, 10, 7))  # $117.15 over last week
    _, row = overview_row(alice, Period.WEEKLY)
    assert (row.available, row.remaining, row.over) == (0, 0, False)
    assert row.meter_max > 0 and row.meter_value == 0
    spend(dining, "10.00", day=date(2026, 10, 13))
    [card] = cards.budget_cards(alice, TODAY)
    assert card.text == (
        "Dining: $10.00 of $0.00 (after $117.15 overspend carried in), $10.00 over with 3 days "
        "left."
    )
    assert card.figures["budget"] == "0.00"
    assert card.figures["budget_note"] == "after $117.15 overspend carried in"
    [cap] = tighten.week(alice, TODAY).caps
    assert (cap.budget, cap.cap, cap.left) == (0, Decimal("10.00"), 0)


def test_a_past_period_shows_what_it_could_spend_then(alice, dining, spend):
    budget_for(alice, dining, "carry_forward", AUG)
    spend(dining, "250.00", day=date(2026, 8, 10))
    spend(dining, "320.00", day=date(2026, 9, 10))
    _, september = overview_row(alice, Period.MONTHLY, SEP)
    assert (september.carried_in, september.remaining) == (Decimal("50"), Decimal("30"))
    _, august = overview_row(alice, Period.MONTHLY, AUG)
    assert (august.carried_in, august.remaining) == (0, Decimal("50"))
    # The next month isn't known yet, and another period length is only the converted amount.
    assert overview_row(alice, Period.MONTHLY, date(2026, 11, 1))[1].carried_in == 0
    assert overview_row(alice, Period.WEEKLY)[1].carried_in == 0
