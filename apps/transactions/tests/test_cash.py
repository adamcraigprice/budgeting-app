"""Cash as a choice on the add form: the account comes with the first purchase that needs it."""

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.banking import services as banking
from apps.banking.models import Account
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.imports import coverage
from apps.transactions import services
from apps.transactions.models import Transaction

from .conftest import add

URL = "/transactions/new/"
OFFER = ("cash", "Cash (a new account)")
COFFEE = {
    "account": "cash",
    "date": "2026-10-03",
    "merchant_name": "Corner Cafe",
    "direction": "out",
    "amount": "3",
}


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


def named_cash(user, **fields):
    fields = {"name": "Cash", "type": "other", **fields}
    return banking.create_account(Actor.for_user(user), **fields)


def choices(client, url=URL):
    return list(client.get(url).context["form"].fields["account"].choices)


def test_cash_comes_with_the_first_purchase_and_is_remembered(signed_in, alice, chequing):
    assert choices(signed_in)[-1] == OFFER
    page = signed_in.post(URL, COFFEE, follow=True).content.decode()
    assert "Added Corner Cafe. Cash is now one of your accounts." in page
    row = Transaction.objects.get()
    assert (row.account.name, row.account.type, row.account.source) == ("Cash", "other", "manual")
    assert (row.user, row.account.user, row.currency) == (alice, alice, "CAD")
    made = AuditEvent.objects.filter(action="create", object_id__in=[row.pk, row.account_id])
    assert {event.object_type for event in made} == {"transactions.transaction", "banking.account"}

    form = signed_in.get(URL).context["form"]
    assert form.initial["account"] == row.account  # the last one used
    assert OFFER not in list(form.fields["account"].choices)
    page = signed_in.post(URL, {**COFFEE, "account": row.account_id}, follow=True).content.decode()
    assert "Added Corner Cafe." in page and "now one of your accounts" not in page
    assert Account.objects.for_user(alice).count() == 2


def test_someone_with_no_accounts_can_start_with_cash(signed_in, alice):
    page = signed_in.get(reverse("transaction_list")).content.decode()
    assert f'href="{URL}">Add a cash purchase' in page
    assert signed_in.get(URL).context["form"].initial["account"] == "cash"
    assert signed_in.post(URL, COFFEE).status_code == 302
    assert [account.name for account in Account.objects.for_user(alice)] == ["Cash"]


@pytest.mark.parametrize("wrong", [{"merchant_name": ""}, {"date": "2062-12-20"}, {"amount": "0"}])
def test_a_purchase_that_isnt_saved_makes_no_account(signed_in, chequing, wrong):
    page = signed_in.post(URL, {**COFFEE, **wrong}).content.decode()
    assert '<option value="cash" selected>' in page
    assert Account.objects.count() == 1 and not Transaction.objects.exists()


def test_the_account_goes_when_the_purchase_fails(signed_in, chequing, monkeypatch):
    def refuse(*args):
        raise ValidationError("Not today.")

    monkeypatch.setattr(services, "learned_category", refuse)
    page = signed_in.post(URL, COFFEE).content.decode()
    assert "Not today." in page and '<option value="cash" selected>' in page
    assert Account.objects.count() == 1
    assert not AuditEvent.objects.filter(object_type="banking.account").exclude(
        object_id=chequing.pk
    )


def test_a_page_from_before_the_account_uses_it(signed_in, alice):
    mine = named_cash(alice)
    signed_in.post(URL, COFFEE)
    assert Transaction.objects.get().account == mine


def test_only_my_own_open_cash_account_counts(signed_in, alice, bob):
    """Bob's isn't mine, and an archived one isn't offered."""
    named_cash(bob)
    old = named_cash(alice)
    banking.update_account(Actor.for_user(alice), old, archived=True)
    assert choices(signed_in)[1:] == [OFFER]
    signed_in.post(URL, COFFEE)
    row = Transaction.objects.get()
    assert row.account.user == alice and row.account != old
    assert Account.objects.for_user(bob).count() == 1


def test_the_edit_form_has_no_new_cash(signed_in, alice, chequing):
    row = add(alice, chequing)
    url = reverse("transaction_update", args=[row.pk])
    assert OFFER not in choices(signed_in, url)
    assert "account" in signed_in.post(url, COFFEE).context["form"].errors
    assert Account.objects.count() == 1


def test_a_new_cash_account_is_never_due_a_statement(signed_in, alice):
    signed_in.post(URL, {**COFFEE, "date": "2026-01-05"})
    assert coverage.coverage(alice, timezone.localdate()) == []
    for name in ("home", "net_worth", "account_list", "import_upload"):
        page = signed_in.get(reverse(name)).content.decode()
        assert "due a new statement" not in page and "up to date" not in page
