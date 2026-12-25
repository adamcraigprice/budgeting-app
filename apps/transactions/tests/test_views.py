import re
from datetime import date
from decimal import Decimal
from urllib.parse import quote

import pytest
from django.urls import reverse
from django.utils import timezone

from apps.banking import services as banking
from apps.core.audit import Actor
from apps.transactions import services
from apps.transactions.models import Category, MerchantRule, Transaction

from .conftest import add, category


@pytest.fixture
def signed_in(client, alice):
    client.force_login(alice)
    return client


# --- Categories ---


def test_category_list_shows_only_mine(signed_in, alice, bob):
    services.create_category(Actor.for_user(bob), name="Bob's hobby")
    services.create_category(Actor.for_user(alice), name="Coffee", parent=category(alice, "Dining"))
    page = signed_in.get(reverse("category_list")).content.decode()
    assert "Groceries" in page and "↳ Coffee" in page
    assert "Bob&#x27;s hobby" not in page
    assert page.index("Expense") < page.index("Income") < page.index("Transfer")


def test_create_category(signed_in, alice):
    response = signed_in.post(
        reverse("category_create"),
        {
            "name": "Coffee",
            "kind": "expense",
            "parent": category(alice, "Dining").pk,
            "color": "amber",
        },
    )
    assert response.status_code == 302
    coffee = Category.objects.get(user=alice, name="Coffee")
    assert (coffee.parent.name, coffee.color) == ("Dining", "amber")


def test_create_category_shows_a_duplicate_name(signed_in, alice):
    response = signed_in.post(
        reverse("category_create"), {"name": "dining", "kind": "expense", "color": "slate"}
    )
    assert response.status_code == 200
    assert "already have a category" in response.content.decode()


def test_parent_choices_are_mine_and_top_level(signed_in, alice, bob):
    response = signed_in.post(
        reverse("category_create"),
        {"name": "Sneaky", "kind": "expense", "parent": category(bob, "Dining").pk},
    )
    assert response.status_code == 200
    assert not Category.objects.filter(name="Sneaky").exists()


def test_edit_category_kind_locked_with_transactions(signed_in, alice, chequing):
    dining = category(alice, "Dining")
    add(alice, chequing, category=dining)
    response = signed_in.post(
        reverse("category_update", args=[dining.pk]),
        {"name": "Eating out", "kind": "income", "color": "orange"},
    )
    assert "kind can&#x27;t change" in response.content.decode()
    response = signed_in.post(
        reverse("category_update", args=[dining.pk]),
        {"name": "Eating out", "kind": "expense", "color": "orange"},
    )
    assert response.status_code == 302
    dining.refresh_from_db()
    assert dining.name == "Eating out"


def test_archive_and_restore_category(signed_in, alice):
    dining = category(alice, "Dining")
    url = reverse("category_archive", args=[dining.pk])
    assert "Archive Dining?" in signed_in.get(url).content.decode()
    signed_in.post(url)
    dining.refresh_from_db()
    assert dining.archived
    signed_in.post(url)
    dining.refresh_from_db()
    assert not dining.archived


def test_delete_category_moves_its_transactions(signed_in, alice, chequing):
    dining, shopping = category(alice, "Dining"), category(alice, "Shopping")
    transaction = add(alice, chequing, category=dining)
    url = reverse("category_delete", args=[dining.pk])
    assert "1 transaction." in signed_in.get(url).content.decode()
    response = signed_in.post(url, {"move_to": shopping.pk})
    assert response.status_code == 302
    transaction.refresh_from_db()
    assert transaction.category == shopping


def test_delete_category_cannot_move_to_another_users(signed_in, alice, bob, chequing):
    dining = category(alice, "Dining")
    add(alice, chequing, category=dining)
    response = signed_in.post(
        reverse("category_delete", args=[dining.pk]), {"move_to": category(bob, "Dining").pk}
    )
    assert response.status_code == 200
    assert Category.objects.filter(pk=dining.pk).exists()


# --- Transactions ---


def test_list_shows_only_mine_with_totals(signed_in, alice, bob, chequing):
    add(alice, chequing, "Pizza Nova", "-12.50")
    add(alice, chequing, "Employer", "1000.00")
    bobs = banking.create_account(Actor.for_user(bob), name="Bob's", type="chequing")
    add(bob, bobs, "Bob's lunch")
    page = signed_in.get(reverse("transaction_list")).content.decode()
    assert "Pizza Nova" in page and "Employer" in page and "Bob&#x27;s lunch" not in page
    assert "2 transactions, net $987.50<" in page


def test_list_filters(signed_in, alice, chequing, visa):
    dining = category(alice, "Dining")
    coffee = services.create_category(Actor.for_user(alice), name="Coffee", parent=dining)
    add(alice, chequing, "Pizza Nova", day=1, category=dining)
    add(alice, visa, "Balzac's", day=5, category=coffee)
    add(alice, chequing, "Mystery", day=9)
    add(alice, chequing, "Employer", "500.00", day=15)
    url = reverse("transaction_list")

    def merchants(**params):
        response = signed_in.get(url, params)
        return {t.merchant_name for t in response.context["object_list"]}

    assert merchants(category=dining.pk) == {"Pizza Nova", "Balzac's"}
    assert merchants(category="none") == {"Mystery", "Employer"}
    assert merchants(account=visa.pk) == {"Balzac's"}
    assert merchants(kind="income") == {"Employer"}
    assert merchants(start="2026-10-05", end="2026-10-09") == {"Balzac's", "Mystery"}
    assert merchants(q="nova") == {"Pizza Nova"}
    # The box looks in categories and accounts too, and reads amounts, days and kinds.
    assert merchants(q="coffee") == {"Balzac's"}
    assert merchants(q="visa") == {"Balzac's"}
    assert merchants(q="over $100") == {"Employer"}
    assert merchants(q="uncategorized expenses") == {"Mystery"}
    assert merchants(q="dining", account=chequing.pk) == {"Pizza Nova"}
    assert merchants(account="not-a-uuid") == {"Pizza Nova", "Balzac's", "Mystery", "Employer"}


def test_list_paginates_and_keeps_filters(signed_in, alice, chequing):
    for day in range(1, 29):
        add(alice, chequing, day=day)
        add(alice, chequing, day=day)
    page = signed_in.get(reverse("transaction_list"), {"q": "pizza"}).content.decode()
    assert "Page 1 of 2" in page and "?q=pizza&amp;page=2" in page


def test_create_transaction_spent_and_received(signed_in, alice, chequing):
    url = reverse("transaction_create")
    assert signed_in.get(url).context["form"].initial["date"] == timezone.localdate()
    assert (
        signed_in.get(url, {"account": chequing.pk}).context["form"].initial["account"] == chequing
    )
    data = {"account": chequing.pk, "date": "2026-10-03", "merchant_name": "Loblaws"}
    response = signed_in.post(url, {**data, "direction": "out", "amount": "84.10"})
    assert response.status_code == 302
    signed_in.post(url, {**data, "merchant_name": "Mom", "direction": "in", "amount": "50"})
    amounts = dict(Transaction.objects.values_list("merchant_name", "amount"))
    assert amounts == {"Loblaws": Decimal("-84.10"), "Mom": Decimal("50.00")}


@pytest.mark.parametrize("amount", ["0", "-5"])
def test_create_needs_a_positive_amount(signed_in, chequing, amount):
    response = signed_in.post(
        reverse("transaction_create"),
        {
            "account": chequing.pk,
            "date": "2026-10-03",
            "merchant_name": "X",
            "direction": "out",
            "amount": amount,
        },
    )
    assert response.status_code == 200 and "above zero" in response.content.decode()
    assert not Transaction.objects.exists()


def test_create_rejects_another_users_account_or_category(signed_in, bob):
    bobs = banking.create_account(Actor.for_user(bob), name="Bob's", type="chequing")
    data = {"date": "2026-10-03", "merchant_name": "X", "direction": "out", "amount": "1"}
    response = signed_in.post(reverse("transaction_create"), {**data, "account": bobs.pk})
    assert response.status_code == 200 and "account" in response.context["form"].errors
    assert not Transaction.objects.exists()


def test_create_rejects_another_users_category(signed_in, bob, chequing):
    data = {"date": "2026-10-03", "merchant_name": "X", "direction": "out", "amount": "1"}
    response = signed_in.post(
        reverse("transaction_create"),
        {**data, "account": chequing.pk, "category": category(bob, "Dining").pk},
    )
    assert "category" in response.context["form"].errors
    assert not Transaction.objects.exists()


def test_create_rejects_a_card_number_in_the_merchant(signed_in, chequing):
    response = signed_in.post(
        reverse("transaction_create"),
        {
            "account": chequing.pk,
            "date": "2026-10-03",
            "merchant_name": "Visa 4520123456789012",
            "direction": "out",
            "amount": "1",
        },
    )
    assert "account or card numbers" in response.content.decode()
    assert not Transaction.objects.exists()


def test_edit_keeps_the_sign_choice(signed_in, alice, chequing):
    transaction = add(alice, chequing, "Pizza Nova", "-12.50")
    url = reverse("transaction_update", args=[transaction.pk])
    form = signed_in.get(url).context["form"]
    assert (form.initial["amount"], form.initial["direction"]) == (Decimal("12.50"), "out")
    response = signed_in.post(
        url,
        {
            "account": chequing.pk,
            "date": "2026-10-01",
            "merchant_name": "Pizza Nova",
            "direction": "in",
            "amount": "12.50",
            "category": category(alice, "Refunds").pk,
        },
    )
    assert response.status_code == 302
    transaction.refresh_from_db()
    assert (transaction.amount, transaction.kind) == (Decimal("12.50"), "income")


def test_imported_rows_get_the_short_form(signed_in, alice, chequing):
    transaction = add(alice, chequing)
    Transaction.objects.filter(pk=transaction.pk).update(source="import")
    url = reverse("transaction_update", args=[transaction.pk])
    form = signed_in.get(url).context["form"]
    assert set(form.fields) == {"merchant_name", "category", "one_off", "notes"}
    signed_in.post(url, {"merchant_name": "Pizza Nova Queen", "amount": "-999"})
    transaction.refresh_from_db()
    assert (transaction.merchant_name, transaction.amount) == (
        "Pizza Nova Queen",
        Decimal("-12.50"),
    )
    assert "Delete" not in signed_in.get(transaction.get_absolute_url()).content.decode()


def test_detail_and_delete(signed_in, alice, chequing):
    transaction = add(alice, chequing, notes="Team lunch")
    page = signed_in.get(transaction.get_absolute_url()).content.decode()
    assert "Team lunch" in page and "−$12.50" in page
    url = reverse("transaction_delete", args=[transaction.pk])
    assert signed_in.post(url).url == reverse("transaction_list")
    assert not Transaction.objects.exists()


def test_htmx_recategorize_returns_the_row_and_offers_the_others(signed_in, alice, chequing):
    first = add(alice, chequing, "Costco")
    add(alice, chequing, "Costco")
    groceries = category(alice, "Groceries")
    response = signed_in.post(
        reverse("transaction_recategorize", args=[first.pk]),
        {"category": groceries.pk, "next": "/transactions/?q=costco"},
        headers={"HX-Request": "true"},
    )
    row = response.content.decode()
    assert row.startswith("<tr") and f'value="{groceries.pk}" selected' in row
    assert "Also move 1 other from Costco" in row and 'value="/transactions/?q=costco"' in row
    assert MerchantRule.objects.get(user=alice).category == groceries

    response = signed_in.post(
        reverse("transaction_apply_category", args=[first.pk]), {"next": "/transactions/?q=costco"}
    )
    # Back to the same row of the same list, not to its top.
    assert response.url == f"/transactions/?q=costco#transaction-{first.pk}"
    assert set(Transaction.objects.values_list("category", flat=True)) == {groceries.pk}


def test_the_row_keeps_its_ids_so_the_focus_comes_back(signed_in, alice, chequing):
    """htmx puts the focus back on the same id after a swap; static/js/forms.js holds a choice
    made with the keys on a picker that saves on change, and says when one didn't get through."""
    row = add(alice, chequing, "Costco")
    page = signed_in.get(reverse("transaction_list")).content.decode()
    swapped = signed_in.post(
        reverse("transaction_recategorize", kwargs={"pk": row.pk}),
        {"category": ""},
        headers={"HX-Request": "true"},
    ).content.decode()
    for html in (page, swapped):
        assert f'<select name="category" id="category-{row.pk}"' in html
        assert f'<a id="merchant-{row.pk}"' in html
        assert 'hx-trigger="change"' in html and 'hx-sync="this:replace"' in html
    assert "js/forms.js" in page


def test_also_move_keeps_the_focus_when_its_row_is_saved_again(signed_in, alice, chequing):
    """Tab out of a picker changed a second time lands on the button, and then the row is
    swapped: the same id lets htmx put the focus back on it."""
    row, _ = add(alice, chequing, "Costco"), add(alice, chequing, "Costco", day=2)
    for name in ("Dining", "Groceries"):
        swapped = signed_in.post(
            reverse("transaction_recategorize", kwargs={"pk": row.pk}),
            {"category": category(alice, name).pk},
            headers={"HX-Request": "true"},
        ).content.decode()
        assert f'id="also-{row.pk}" class="small">Also move 1 other' in swapped


def test_a_transaction_goes_back_to_the_list_it_was_opened_from(signed_in, alice, chequing):
    row = add(alice, chequing, "Costco")
    listed = signed_in.get(reverse("transaction_list") + "?q=costco&start=2026-01-01")
    opened = f"{row.get_absolute_url()}?next=%2Ftransactions%2F%3Fq%3Dcostco%26start%3D2026-01-01"
    assert f'href="{opened}"' in listed.content.decode()
    back = f"/transactions/?q=costco&amp;start=2026-01-01#transaction-{row.pk}"
    assert f'<a href="{back}">← Back to your list</a>' in signed_in.get(opened).content.decode()
    plain = '<a href="/transactions/">← All transactions</a>'
    for url in (row.get_absolute_url(), row.get_absolute_url() + "?next=https://evil.example/"):
        assert plain in signed_in.get(url).content.decode()


def test_recategorize_without_htmx(signed_in, alice, chequing):
    transaction = add(alice, chequing)
    url = reverse("transaction_recategorize", args=[transaction.pk])
    assert signed_in.get(url).status_code == 200
    response = signed_in.post(url, {"category": category(alice, "Dining").pk})
    assert response.url == transaction.get_absolute_url()


def test_recategorize_refuses_another_users_category(signed_in, alice, bob, chequing):
    transaction = add(alice, chequing)
    response = signed_in.post(
        reverse("transaction_recategorize", args=[transaction.pk]),
        {"category": category(bob, "Dining").pk},
    )
    assert response.status_code == 200
    transaction.refresh_from_db()
    assert transaction.category is None


def test_next_must_stay_on_this_site(signed_in, alice, chequing):
    transaction = add(alice, chequing)
    response = signed_in.post(
        reverse("transaction_recategorize", args=[transaction.pk]),
        {"category": "", "next": "https://evil.example/"},
    )
    assert response.url == transaction.get_absolute_url()


def test_mark_and_unmark_transfer_pages(signed_in, alice, chequing, visa):
    payment = add(alice, chequing, "Visa payment", "-500.00", day=10)
    received = add(alice, visa, "Payment received", "500.00", day=11)
    url = reverse("transaction_transfer", args=[payment.pk])
    assert "Payment received" in signed_in.get(url).content.decode()
    assert signed_in.post(url, {"pair": received.pk}).url == payment.get_absolute_url()
    received.refresh_from_db()
    assert received.transfer_pair == payment
    page = signed_in.get(payment.get_absolute_url()).content.decode()
    assert "Other half" in page and "Not a transfer" in page

    signed_in.post(reverse("transaction_unmark_transfer", args=[payment.pk]))
    payment.refresh_from_db()
    assert (payment.kind, payment.transfer_pair) == ("expense", None)


def test_marking_it_again_starts_from_its_other_half(signed_in, alice, chequing, visa):
    payment = add(alice, chequing, "CIBC Visa", "-560.64", day=12)
    received = add(alice, visa, "Payment Thank You", "560.64", day=12)
    add(alice, visa, "Refund", "560.64", day=15)  # farther away
    url = reverse("transaction_transfer", args=[payment.pk])
    form = signed_in.get(url).context["form"]
    assert form["pair"].value() == received.pk
    page = signed_in.get(url).content.decode()
    assert "the other half goes on counting as income" in page and "$560.64" in page
    assert "None of these" in page
    done = signed_in.post(url, {"pair": received.pk}, follow=True).content.decode()
    assert "Marked as a transfer, and so is its other half in" in done
    # "Change linked half" starts from the one it has.
    assert signed_in.get(url).context["form"]["pair"].value() == received.pk
    ask = signed_in.get(reverse("transaction_unmark_transfer", args=[payment.pk])).content.decode()
    assert "counts as spending again." in ask and "counts as income again too." in ask

    signed_in.post(reverse("transaction_unmark_transfer", args=[payment.pk]))
    alone = signed_in.post(url, {"pair": ""}, follow=True).content.decode()
    assert "Nothing was linked to it, so its other half still counts." in alone
    received.refresh_from_db()
    assert received.kind == "income"


def test_two_equal_halves_are_left_to_pick(signed_in, alice, chequing, visa):
    payment = add(alice, chequing, "Visa payment", "-50.00", day=10)
    for name in ("Payment one", "Payment two"):
        add(alice, visa, name, "50.00", day=11)
    form = signed_in.get(reverse("transaction_transfer", args=[payment.pk])).context["form"]
    assert form["pair"].value() is None


def test_transfer_pair_must_be_a_candidate(signed_in, alice, bob, chequing):
    payment = add(alice, chequing, "Visa payment", "-500.00")
    bobs = banking.create_account(Actor.for_user(bob), name="Bob's", type="chequing")
    bob_half = add(bob, bobs, "Payment", "500.00")
    response = signed_in.post(
        reverse("transaction_transfer", args=[payment.pk]), {"pair": bob_half.pk}
    )
    assert response.status_code == 200
    bob_half.refresh_from_db()
    assert bob_half.transfer_pair is None and bob_half.kind == "income"


# --- E-transfer labels ---


def e_transfer(user, account, raw="[CW] INTERAC E-TRANSFER SENT JANE EXAMPLE", amount="-1500"):
    from .test_labels import synced

    return synced(user, account, raw, amount)


def test_detail_offers_label_this_person_on_e_transfers_only(signed_in, alice, chequing):
    row = e_transfer(alice, chequing)
    page = signed_in.get(reverse("transaction_detail", args=[row.pk])).content.decode()
    assert "Label this person" in page
    assert "Don't type the person's name; labels are stored in plain text." in page
    other = add(alice, chequing)
    page = signed_in.get(reverse("transaction_detail", args=[other.pk])).content.decode()
    assert "Label this person" not in page


def test_label_this_person(signed_in, alice, chequing):
    row = e_transfer(alice, chequing)
    received = e_transfer(alice, chequing, "Interac e-Transfer from Jane Example", "300")
    response = signed_in.post(reverse("transaction_label", args=[row.pk]), {"label": "Rent"})
    assert response.status_code == 302
    assert set(Transaction.objects.values_list("merchant_name", flat=True)) == {"Rent"}
    assert "Labelled 2 transactions as Rent" in signed_in.get(response.url).content.decode()
    assert Transaction.objects.get(pk=received.pk).merchant_name == "Rent"


def test_label_refuses_account_numbers_and_other_rows(signed_in, alice, chequing):
    row = e_transfer(alice, chequing)
    response = signed_in.post(
        reverse("transaction_label", args=[row.pk]), {"label": "Rent 123456789"}
    )
    assert response.status_code == 200
    other = add(alice, chequing)
    page = signed_in.get(reverse("transaction_label", args=[other.pk])).content.decode()
    assert "Only an e-transfer" in page
    response = signed_in.post(reverse("transaction_label", args=[other.pk]), {"label": "Rent"})
    assert response.status_code == 200
    assert Transaction.objects.get(pk=other.pk).merchant_name == "Pizza Nova"


def test_labels_page_shows_counts_never_names(signed_in, alice, bob, chequing):
    row = e_transfer(alice, chequing)
    e_transfer(alice, chequing, "Received from Jane Example", "25")
    services.set_label(Actor.for_user(alice), row, "Rent")
    bob_account = banking.create_account(Actor.for_user(bob), name="Bob's", type="chequing")
    services.set_label(Actor.for_user(bob), e_transfer(bob, bob_account), "Bob's label")
    page = signed_in.get(reverse("label_list")).content.decode()
    assert "Rent" in page and ">2</a>" in page
    assert "Bob&#x27;s label" not in page
    assert "jane" not in page.casefold()
    assert 'href="/labels/"' in signed_in.get(reverse("settings")).content.decode()


def test_rename_and_delete_label(signed_in, alice, chequing):
    row = e_transfer(alice, chequing)
    label, _ = services.set_label(Actor.for_user(alice), row, "Rent")
    assert signed_in.get(reverse("label_update", args=[label.pk])).status_code == 200
    response = signed_in.post(reverse("label_update", args=[label.pk]), {"label": "Landlord"})
    assert response.status_code == 302
    assert Transaction.objects.get(pk=row.pk).merchant_name == "Landlord"
    assert (
        "Delete Landlord?"
        in signed_in.get(reverse("label_delete", args=[label.pk])).content.decode()
    )
    signed_in.post(reverse("label_delete", args=[label.pk]))
    assert Transaction.objects.get(pk=row.pk).merchant_name == "E-transfer (sent)"


def test_list_says_what_narrows_it_and_how_to_take_it_away(signed_in, alice, chequing):
    add(alice, chequing, "Pizza Nova", "-60.00", day=3)
    params = {"q": "pizza over $50", "account": chequing.pk, "page": 1}
    response = signed_in.get(reverse("transaction_list"), params)
    account = f"account={chequing.pk}"
    assert response.context["active_filters"] == [
        ("over $50", f"/transactions/?q=pizza&{account}"),
        (chequing.name, "/transactions/?q=pizza+over+%2450"),
    ]
    page = response.content.decode()
    assert 'aria-label="Remove over $50"' in page and "Searches to try" not in page
    # Nothing narrowed: searches to try instead.
    assert "?q=over%20%24100" in signed_in.get(reverse("transaction_list")).content.decode()


def test_list_groups_by_day(signed_in, alice, chequing, monkeypatch):
    monkeypatch.setattr("django.utils.timezone.localdate", lambda *args: date(2026, 10, 9))
    add(alice, chequing, "Later", day=9)
    add(alice, chequing, "Earlier", day=8)
    add(alice, chequing, "Pizza Nova", day=5)
    add(alice, chequing, "Pizza Nova", day=5)
    page = signed_in.get(reverse("transaction_list")).content.decode()
    days = re.findall(r'<tr class="day"><th colspan="3" scope="rowgroup">([^<]+)</th>', page)
    assert days == ["Today", "Yesterday", "Monday, October 5"]


def test_a_search_with_no_matches_offers_the_assistant_with_ai_on(signed_in, alice, chequing):
    from apps.ai.tests.conftest import make_key, make_settings

    add(alice, chequing)
    url = reverse("transaction_list")
    page = signed_in.get(url, {"q": "biggest splurge"}).content.decode()
    assert "No transactions match." in page and "data-ask" not in page.split("<main")[1]
    make_key(alice)
    make_settings(alice, enabled=True)
    page = signed_in.get(url, {"q": "biggest splurge"}).content.decode()
    assert 'data-ask="biggest splurge"' in page


def test_a_typed_in_entry_starts_from_the_last_account_used(signed_in, alice, bob, chequing, visa):
    url = reverse("transaction_create")

    def starts_from(query=""):
        return signed_in.get(url + query).context["form"].initial["account"]

    assert starts_from() is None  # two accounts, none used yet
    add(alice, visa)
    imported = add(alice, chequing)
    Transaction.objects.filter(pk=imported.pk).update(source="import")
    assert starts_from() == visa
    assert starts_from(f"?account={chequing.pk}") == chequing
    visa.archived = True
    visa.save()
    assert starts_from() == chequing  # the only one left
    names = list(signed_in.get(url).context["form"].fields)
    assert names[:5] == ["amount", "direction", "merchant_name", "account", "date"]


def test_a_date_decades_away_is_refused(signed_in, chequing):
    data = {
        "account": chequing.pk,
        "date": "2062-12-20",
        "merchant_name": "Cafe",
        "direction": "out",
        "amount": "3.00",
    }
    page = signed_in.post(reverse("transaction_create"), data).content.decode()
    assert "years from now. Check the year." in page
    assert not Transaction.objects.exists()


def test_a_transactions_pages_keep_the_list_it_was_opened_from(signed_in, alice, chequing):
    """Edit, then Save or Cancel: its page still leads back to the search."""
    row, other = add(alice, chequing, "Costco"), add(alice, chequing, "Costco", day=2)
    Transaction.objects.filter(pk=other.pk).update(category=None, category_source="")
    url = row.get_absolute_url()
    page = f"{url}?next=%2Ftransactions%2F%3Fq%3Dcostco"
    crumb = f'<a href="/transactions/?q=costco#transaction-{row.pk}">← Back to your list</a>'
    html = signed_in.get(page).content.decode()
    assert crumb in html
    dining = category(alice, "Dining").pk
    edited = {"account": chequing.pk, "date": "2026-10-01", "merchant_name": "Costco"}
    edited |= {"direction": "out", "amount": "9.00"}
    for name, data in (
        ("update", edited),
        ("one_off", {"one_off": "yes"}),
        ("recategorize", {"category": dining}),
        ("transfer", {}),
        ("unmark_transfer", {}),
    ):
        path = reverse(f"transaction_{name}", args=[row.pk])
        opened = f"{path}?next={quote(page, safe='')}"
        if name != "unmark_transfer":  # not offered until it's a transfer
            assert f'href="{opened}"' in html
        assert f'href="{page}"' in signed_in.get(opened).content.decode()  # Cancel
        response = signed_in.post(opened, data)
        if name == "recategorize":  # asks about Costco's other row first
            path = reverse("transaction_apply_category", args=[row.pk])
            assert response.url == f"{path}?next={quote(page, safe='')}"
            assert f'href="{page}"' in signed_in.get(response.url).content.decode()
            response = signed_in.post(response.url)
        assert response.url == page, name
    # A deleted one has no page to come back to: straight to the list.
    delete = f"{reverse('transaction_delete', args=[row.pk])}?next=%2Ftransactions%2F%3Fq%3Dcostco"
    assert f'href="{delete}"' in html
    assert f'href="{page}"' in signed_in.get(delete).content.decode()
    assert signed_in.post(delete).url == "/transactions/?q=costco"


def test_deleting_a_label_goes_back_to_where_it_was_asked(signed_in, alice, chequing):
    """From an e-transfer's page to that page, search kept; from the Labels page to that."""
    row = e_transfer(alice, chequing)
    label, _ = services.set_label(Actor.for_user(alice), row, "Rent")
    path = reverse("label_delete", args=[label.pk])
    url = row.get_absolute_url()
    for page in (url, f"{url}?next=%2Ftransactions%2F%3Fq%3Drent"):
        opened = f"{path}?next={quote(page, safe='')}"
        assert f'href="{opened}"' in signed_in.get(page).content.decode()
        assert f'<a href="{page}">Cancel</a>' in signed_in.get(opened).content.decode()
    assert signed_in.post(opened).url == page
    label, _ = services.set_label(Actor.for_user(alice), row, "Rent")
    path = reverse("label_delete", args=[label.pk])
    for asked in (path, f"{path}?next=https://evil.example/"):
        assert '<a href="/labels/">Cancel</a>' in signed_in.get(asked).content.decode()
    assert signed_in.post(asked).url == "/labels/"


def test_a_transactions_pages_ignore_a_next_on_another_site(signed_in, alice, chequing):
    row = add(alice, chequing, "Costco")
    for name in ("update", "one_off", "transfer", "recategorize"):
        url = reverse(f"transaction_{name}", args=[row.pk]) + "?next=https://evil.example/"
        page = signed_in.get(url).content.decode()
        assert f'href="{row.get_absolute_url()}"' in page and "evil.example" not in page
