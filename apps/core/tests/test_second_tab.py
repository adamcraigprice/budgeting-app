"""An edit form saved from a page opened before the last change (core.forms.OwnedModelForm)."""

import re
from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.banking import services as banking
from apps.core.audit import Actor
from apps.core.forms import OPENED
from apps.transactions import services
from apps.transactions.models import Category

pytestmark = pytest.mark.django_db


@pytest.fixture
def chequing(alice):
    return banking.create_account(Actor.for_user(alice), name="Chequing", type="chequing")


@pytest.fixture
def row(client, alice, chequing):
    client.force_login(alice)
    return services.create_transaction(
        Actor.for_user(alice),
        account=chequing,
        date=date(2026, 12, 1),
        merchant_name="Two Tab Shop",
        amount=Decimal("-12.34"),
        notes="",
    )


def stamp(response):
    return re.search(rf'name="{OPENED}" value="([^"]+)"', response.content.decode()).group(1)


def open_tab(client, row):
    """What a browser posts back from the edit page when nothing is touched."""
    page = client.get(reverse("transaction_update", args=[row.pk]))
    form, data = page.context["form"], {OPENED: stamp(page)}
    for name in ("account", "date", "merchant_name", "direction", "amount", "one_off", "notes"):
        data[name] = form[name].value() or ""
    data["category"] = form["category"].value() or ""
    return data


def save(client, row, data, **changes):
    response = client.post(reverse("transaction_update", args=[row.pk]), {**data, **changes})
    row.refresh_from_db()
    return response


def test_a_field_left_alone_keeps_what_the_other_tab_saved(client, row):
    a, b = open_tab(client, row), open_tab(client, row)
    assert save(client, row, a, amount="99.99").status_code == 302
    assert save(client, row, b, notes="with Sam").status_code == 302
    assert (row.amount, row.notes) == (Decimal("-99.99"), "with Sam")


def test_saving_an_old_tab_untouched_changes_nothing(client, row, alice):
    old = open_tab(client, row)
    groceries = Category.objects.for_user(alice).get(name="Groceries")
    save(
        client,
        row,
        open_tab(client, row),
        amount="99.99",
        direction="in",
        date="2026-12-03",
        category=str(groceries.pk),
        notes="one\r\ntwo",
    )
    before = (row.amount, row.date, row.category, row.notes, row.merchant_name)
    assert save(client, row, old).status_code == 302
    assert before == (row.amount, row.date, row.category, row.notes, row.merchant_name)
    assert before[:3] == (Decimal("99.99"), date(2026, 12, 3), groceries)


def test_the_same_field_changed_twice_asks_first(client, row):
    a, b = open_tab(client, row), open_tab(client, row)
    save(client, row, a, amount="99.99", notes="from the first tab")
    response = save(client, row, b, amount="20", merchant_name="Corner Shop")
    form = response.context["form"]
    assert form.errors == {
        "amount": ["This was changed to 99.99 while this page was open. Save again to use yours."]
    }
    assert row.amount == Decimal("-99.99") and row.merchant_name == "Two Tab Shop"
    # What they typed is still there, beside what the other tab saved.
    assert form["amount"].value() == "20" and form["merchant_name"].value() == "Corner Shop"
    assert form["notes"].value() == "from the first tab"

    again = {name: form[name].value() or "" for name in b if name != OPENED}
    again[OPENED] = stamp(response)
    assert save(client, row, again).status_code == 302
    assert (row.amount, row.merchant_name) == (Decimal("-20"), "Corner Shop")
    assert row.notes == "from the first tab"


def test_the_error_names_a_choice_by_its_label(client, row, alice):
    dining, groceries = (
        Category.objects.for_user(alice).get(name=n) for n in ("Dining", "Groceries")
    )
    a, b = open_tab(client, row), open_tab(client, row)
    save(client, row, a, category=str(dining.pk), date="2026-12-03")
    form = save(client, row, b, category=str(groceries.pk), date="2026-12-04").context["form"]
    assert "changed to Dining while" in form.errors["category"][0]
    assert "changed to Dec 3, 2026 while" in form.errors["date"][0]


def test_the_same_change_in_both_is_no_clash(client, row):
    a, b = open_tab(client, row), open_tab(client, row)
    save(client, row, a, amount="99.99")
    assert save(client, row, b, amount="99.99").status_code == 302


def test_a_checkbox_follows_too(client, alice, chequing):
    client.force_login(alice)
    url = reverse("account_update", args=[chequing.pk])
    page = client.get(url)
    form = page.context["form"]
    old = {name: form[name].value() or "" for name in form.fields if name != "include_in_net_worth"}
    old |= {"include_in_net_worth": "on", OPENED: stamp(page)}
    client.post(url, {k: v for k, v in old.items() if k != "include_in_net_worth"})
    client.post(url, {**old, "notes": "joint"})
    chequing.refresh_from_db()
    assert chequing.include_in_net_worth is False and chequing.notes == "joint"


def test_nothing_hidden_on_an_add_form(client, alice):
    client.force_login(alice)
    assert OPENED not in client.get(reverse("transaction_create")).content.decode()


def test_a_stamp_that_makes_no_sense_is_ignored(client, row):
    data = {**open_tab(client, row), OPENED: "amount amount: x:y:z"}
    assert save(client, row, data, notes="fine").status_code == 302
    assert row.notes == "fine"
