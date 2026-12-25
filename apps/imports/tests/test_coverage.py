"""Which accounts need a statement, and what to download (coverage.py)."""

from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.banking import services as banking
from apps.banking.models import Account
from apps.core.audit import Actor
from apps.imports import coverage, services
from apps.imports.models import ImportBatch
from apps.plaid_sync.models import ItemStatus, PlaidItem
from apps.plaid_sync.tests.conftest import make_credentials, make_item

TODAY = date(2026, 12, 20)


def at(day):
    return timezone.make_aware(datetime.combine(day, datetime.min.time())) + timedelta(hours=12)


def linked(user, updated, name="BMO Chequing", type="chequing", **fields):
    """An account whose bank Plaid last updated on `updated`, though it answered on TODAY."""
    item = make_item(make_credentials(user))
    values = {
        "institution_name": "BMO Bank of Montreal",
        "transactions_updated_at": at(updated),
        "update_status_checked_at": at(TODAY),
    }
    PlaidItem.objects.filter(pk=item.pk).update(**(values | fields))
    item.refresh_from_db()
    return Account.objects.create(
        user=user, source="plaid", plaid_item=item, plaid_account_id="a1", name=name, type=type
    )


def imported(user, account, through):
    data = f"{through:%Y-%m-%d},COFFEE,1.00,,4500********1234\n".encode()
    batch = services.create_batch(Actor.for_user(user), account, data)
    services.confirm_group(Actor.for_user(user), batch.group)
    return batch


def test_a_bank_plaid_stopped_updating_is_behind_since_its_last_update(alice):
    account = linked(alice, date(2026, 12, 9))
    (found,) = coverage.coverage(alice, TODAY)
    assert (found.account, found.reason, found.through) == (
        account,
        coverage.STUCK,
        date(2026, 12, 9),
    )
    assert found.is_behind and found.days == 11
    assert found.download_from == date(2026, 12, 6)  # late-posting purchases
    assert found.steps.bank == "BMO"


def test_a_statement_catches_it_up(alice):
    account = linked(alice, date(2026, 11, 1))
    imported(alice, account, date(2026, 12, 18))
    (found,) = coverage.coverage(alice, TODAY)
    assert found.through == date(2026, 12, 18) and not found.is_behind
    assert coverage.behind(alice, TODAY) == []


def ofx(start, end, downloaded, purchase):
    return f"""OFXHEADER:100

<OFX><CREDITCARDMSGSRSV1><CCSTMTTRNRS><CCSTMTRS><CURDEF>CAD
<CCACCTFROM><ACCTID>4500123412341234</CCACCTFROM>
<BANKTRANLIST><DTSTART>{start:%Y%m%d}<DTEND>{end:%Y%m%d}
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>{purchase:%Y%m%d}<TRNAMT>-5.00<FITID>1<NAME>COFFEE</STMTTRN>
</BANKTRANLIST><LEDGERBAL><BALAMT>-5.00<DTASOF>{downloaded:%Y%m%d}</LEDGERBAL>
</CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1></OFX>""".encode()


def test_an_old_month_downloaded_today_covers_only_that_month(alice):
    actor = Actor.for_user(alice)
    visa = banking.create_account(actor, user=alice, name="Visa", type="credit_card")
    october = ofx(date(2026, 10, 1), date(2026, 10, 31), TODAY, date(2026, 10, 9))
    batch = services.create_batch(actor, visa, october)
    services.confirm_group(actor, batch.group, closing={batch.pk: Decimal("5.00")})
    batch.refresh_from_db()
    assert batch.closing_date == TODAY  # the balance is today's
    (found,) = coverage.coverage(alice, TODAY)
    assert found.through == date(2026, 10, 31) and found.is_behind


def test_a_working_bank_isnt_listed(alice):
    linked(alice, TODAY)
    assert coverage.coverage(alice, TODAY) == []


def test_a_consent_about_to_expire_still_syncs(alice):
    linked(alice, TODAY, status=ItemStatus.PENDING_EXPIRATION)
    assert coverage.coverage(alice, TODAY) == []


def test_a_bank_to_reconnect_is_listed_as_that(alice):
    linked(alice, date(2026, 12, 1), status=ItemStatus.LOGIN_REQUIRED)
    (found,) = coverage.behind(alice, TODAY)
    assert found.reason == coverage.RECONNECT


@pytest.mark.parametrize(
    ("through", "behind"), [(date(2026, 11, 20), False), (date(2026, 11, 10), True)]
)
def test_an_account_kept_up_by_importing_is_due_after_a_statement_period(alice, through, behind):
    account = banking.create_account(
        Actor.for_user(alice), user=alice, name="Tangerine", type="savings",
        institution_name="Tangerine",
    )  # fmt: skip
    imported(alice, account, through)
    (found,) = coverage.coverage(alice, TODAY)
    assert found.reason == coverage.IMPORTS and found.is_behind is behind
    assert "website (not the app)" in found.steps.text


def test_a_hand_kept_account_and_anothers_arent_listed(alice, bob, chequing):
    linked(bob, date(2026, 12, 1))
    assert coverage.coverage(alice, TODAY) == []


def test_an_archived_account_isnt_listed(alice):
    account = linked(alice, date(2026, 12, 1))
    Account.objects.filter(pk=account.pk).update(archived=True)
    assert coverage.coverage(alice, TODAY) == []


def test_unknown_banks_get_general_steps():
    assert coverage.steps_for("Meridian") is coverage.ANY_BANK
    assert coverage.steps_for("") is coverage.ANY_BANK


@pytest.mark.parametrize("name", ["import_list", "import_upload"])
def test_import_pages_say_what_to_download(client, alice, monkeypatch, name):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args, **kwargs: TODAY)
    linked(alice, date(2026, 12, 9))
    client.force_login(alice)
    html = client.get(reverse(name)).content.decode()
    assert "Dec 6 to Dec 20" in html
    assert "How at BMO" in html
    assert "Banks Plaid isn" not in html  # the panel says it instead of the banner


def test_home_says_which_account_needs_a_statement_and_then_stops(client, alice, monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args, **kwargs: TODAY)
    account = linked(alice, date(2026, 12, 9))
    client.force_login(alice)
    html = client.get(reverse("home")).content.decode()
    assert (
        "BMO Bank of Montreal hasn&#x27;t updated since Dec 9. A statement brings BMO Chequing up "
        "to date." in html
    )
    assert "Banks Plaid isn" not in html
    imported(alice, account, date(2026, 12, 19))
    assert ImportBatch.objects.get().status == "committed"
    assert 'data-need="behind"' not in client.get(reverse("home")).content.decode()


def test_the_banner_stops_once_a_statement_has_caught_the_bank_up(client, alice, monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args, **kwargs: TODAY)
    account = linked(alice, date(2026, 12, 9))
    client.force_login(alice)
    page = reverse("transaction_list")
    assert "Banks Plaid isn" in client.get(page).content.decode()
    imported(alice, account, date(2026, 12, 19))
    assert "Banks Plaid isn" not in client.get(page).content.decode()
    # An account of the same bank with no statement yet still needs one.
    Account.objects.create(
        user=alice,
        source="plaid",
        plaid_item=account.plaid_item,
        plaid_account_id="a2",
        name="BMO Savings",
        type="savings",
    )
    assert "Banks Plaid isn" in client.get(page).content.decode()


def test_every_page_gives_the_same_day_after_a_partial_statement(client, alice, monkeypatch):
    """ISSUE-505: the banner gave Plaid's own last day, as if the import hadn't counted."""
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args, **kwargs: TODAY)
    account = linked(alice, date(2026, 12, 2))
    imported(alice, account, date(2026, 12, 9))
    client.force_login(alice)
    pages = {
        name: client.get(reverse(name)).content.decode()
        for name in ("home", "transaction_list", "import_list")
    }
    assert "hasn&#x27;t updated since Dec 9." in pages["home"]
    assert "BMO Bank of Montreal hasn't updated since Dec 9." in pages["transaction_list"]
    assert "updated through Dec 9" in pages["import_list"]


def test_the_banner_gives_the_day_of_the_account_longest_behind(alice):
    account = linked(alice, date(2026, 12, 2))
    imported(alice, account, date(2026, 12, 9))
    Account.objects.create(
        user=alice,
        source="plaid",
        plaid_item=account.plaid_item,
        plaid_account_id="a2",
        name="BMO Savings",
        type="savings",
    )
    (item,) = coverage.still_behind(alice, [account.plaid_item], TODAY)
    assert item.behind_since == coverage.behind(alice, TODAY)[0].through == date(2026, 12, 2)


def test_the_banner_stays_while_investments_are_stuck_too(alice):
    account = linked(alice, date(2026, 12, 9), investments_updated_at=at(date(2026, 12, 1)))
    imported(alice, account, date(2026, 12, 19))
    item = account.plaid_item
    assert coverage.still_behind(alice, [item], TODAY) == [item]
    assert item.behind_since == date(2026, 12, 1)  # the investments' own last update
