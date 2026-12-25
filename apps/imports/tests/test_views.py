import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.core.audit import Actor
from apps.imports import services
from apps.imports.models import BatchStatus, ImportBatch
from apps.transactions.models import Category, Transaction


@pytest.fixture
def client_alice(client, alice):
    client.force_login(alice)
    return client


@pytest.fixture
def batch(alice, chequing, bmo_bank_csv):
    return services.create_batch(Actor.for_user(alice), chequing, bmo_bank_csv)


def upload(client, account, data, name="statement.csv"):
    return client.post(
        reverse("import_upload"),
        {"account": account.pk, "file": SimpleUploadedFile(name, data, "text/csv")},
    )


def review_data(batch, **overrides):
    """What the review form posts untouched: every row ticked, suggestions kept."""
    data = {}
    for row in batch.rows.all():
        data[f"include_{row.pk}"] = "on"
        data[f"category_{row.pk}"] = str(row.category_id or "")
    data.update(overrides)
    return data


def test_upload_goes_to_the_review(client_alice, chequing, bmo_bank_csv):
    response = upload(client_alice, chequing, bmo_bank_csv)
    batch = ImportBatch.objects.get()
    assert response.status_code == 302
    assert response.url == batch.group.get_absolute_url()
    page = client_alice.get(response.url)
    assert page.status_code == 200
    assert b"Pizza Nova" in page.content
    assert b"E-transfer (sent)" in page.content
    assert b"5000111122223333" not in page.content


def test_upload_lists_only_own_active_accounts(client_alice, chequing, bob):
    from apps.banking import services as banking

    banking.create_account(Actor.for_user(bob), name="Bob's account", type="chequing")
    response = client_alice.get(reverse("import_upload"))
    assert list(response.context["form"].fields["account"].queryset) == [chequing]


def test_upload_into_another_users_account_is_refused(client, bob, chequing, bmo_bank_csv):
    client.force_login(bob)
    response = upload(client, chequing, bmo_bank_csv)
    assert response.status_code == 200
    assert "account" in response.context["form"].errors
    assert not ImportBatch.objects.exists()


def test_unrecognised_file_asks_for_its_columns(client_alice, chequing):
    response = upload(client_alice, chequing, b"Date,Amount\n2026-10-01,1\n")
    assert response.status_code == 200
    assert response.context["mapping_form"].names == ["Date", "Amount"]
    assert b"seen this layout before" in response.content
    assert not ImportBatch.objects.exists()


def test_unmappable_file_shows_an_error(client_alice, chequing):
    response = upload(client_alice, chequing, b"just a title\n")
    assert response.status_code == 200
    assert "recognise" in str(response.context["form"].errors["file"])


def test_files_over_4mb_are_refused(client_alice, chequing):
    response = upload(client_alice, chequing, b"x" * (4 * 1024 * 1024 + 1))
    assert "4 MB" in str(response.context["form"].errors["file"])


def test_a_3mb_upload_stays_in_memory_and_arrives(client_alice, chequing, bmo_bank_csv):
    # Over Django's default 2.5 MB, where the memory-only handler would silently drop the file.
    padding = b"\r\n" * (3 * 1024 * 1024 // 2)
    response = upload(client_alice, chequing, bmo_bank_csv + padding)
    assert response.status_code == 302
    assert ImportBatch.objects.get().row_count == 6


def test_confirm_with_choices(client_alice, alice, batch):
    rows = {row.merchant_name: row for row in batch.rows.all()}
    shopping = Category.objects.get(user=alice, name="Shopping")
    loblaws, payroll = rows["Loblaws"], rows["Payroll Deposit Acme Corp"]
    data = review_data(batch, **{f"category_{loblaws.pk}": str(shopping.pk)})
    del data[f"include_{payroll.pk}"]

    response = client_alice.post(batch.group.get_absolute_url(), data)

    assert response.status_code == 302
    batch.refresh_from_db()
    assert batch.status == BatchStatus.COMMITTED
    assert batch.committed_count == 5
    assert Transaction.objects.get(merchant_name="Loblaws").category == shopping
    page = client_alice.get(batch.get_absolute_url())
    assert b"Undo this import" in page.content


def test_rows_say_which_ones_share_a_pick(client_alice, alice, chequing):
    """static/js/imports.js puts a picked category on the merchant's other rows."""
    rows = [
        "First Bank Card,Transaction Type,Date Posted, Transaction Amount,Description",
        "'500000',DEBIT,20261207,-31.78,LAZEEZ SHAWARMA WATERLOO ON",
        "'500000',DEBIT,20261223,-17.44,LAZEEZ SHAWARMA WATERLOO ON",
        "'500000',DEBIT,20261224,-20.00,[CW]INTERAC E-TRANSFER SENT JANE EXAMPLE",
    ]
    data = "\r\n".join(rows).encode()
    batch = services.create_batch(Actor.for_user(alice), chequing, data)
    page = client_alice.get(batch.group.get_absolute_url()).content.decode()
    assert page.count('data-merchant="lazeez shawarma"') == 2
    # An e-transfer's merchant doesn't say who it was to, so it never takes another's pick.
    assert page.count('data-merchant=""') == 1


def test_every_tick_box_and_category_says_which_row_its_for(client_alice, batch):
    page = client_alice.get(batch.group.get_absolute_url()).content.decode()
    row = batch.rows.get(merchant_name="Pizza Nova")
    day = f"{row.date:%b} {row.date.day}"
    assert f'aria-label="Import Pizza Nova, −${abs(row.amount)}, {day}"' in page
    assert 'aria-label="Category for Pizza Nova"' in page


def test_a_file_across_two_years_says_so_everywhere(client_alice, alice, chequing):
    actor = Actor.for_user(alice)
    lines = [
        "First Bank Card,Transaction Type,Date Posted, Transaction Amount,Description",
        "'500000',DEBIT,20240102,-12.00,[PR]PIZZA NOVA",
        "'500000',DEBIT,20251130,-13.00,[PR]PIZZA NOVA",
    ]
    batch = services.create_batch(actor, chequing, "\r\n".join(lines).encode())
    span = "Jan 2, 2024 to Nov 30, 2025"
    review = client_alice.get(batch.group.get_absolute_url()).content.decode()
    assert span in review and '<td class="c-date">Jan 2, 2024</td>' in review
    services.confirm_group(actor, batch.group)
    for url in (batch.group.get_absolute_url(), batch.get_absolute_url()):
        assert span in client_alice.get(url).content.decode()


def test_confirm_rejects_another_users_category(client_alice, bob, batch):
    theirs = Category.objects.filter(user=bob).first() or Category.objects.create(
        user=bob, name="Theirs"
    )
    row = batch.rows.first()
    response = client_alice.post(
        batch.group.get_absolute_url(),
        review_data(batch, **{f"category_{row.pk}": str(theirs.pk)}),
    )
    assert response.status_code == 200
    assert response.context["form"].errors
    assert not Transaction.objects.exists()


def test_confirming_a_committed_batch_does_nothing(client_alice, alice, batch):
    data = review_data(batch)
    services.confirm_batch(Actor.for_user(alice), batch)
    response = client_alice.post(batch.group.get_absolute_url(), data, follow=True)
    assert b"Nothing in this import is waiting for review" in response.content
    assert Transaction.objects.count() == 6


def test_same_file_warning(client_alice, alice, batch, chequing, bmo_bank_csv):
    again = services.create_batch(Actor.for_user(alice), chequing, bmo_bank_csv)
    response = client_alice.get(again.get_absolute_url(), follow=True)
    assert response.redirect_chain == [(again.group.get_absolute_url(), 302)]
    assert b"uploaded this exact file before" in response.content


def test_a_file_already_in_another_account_starts_unticked(
    client_alice, alice, batch, mastercard, bmo_bank_csv
):
    actor = Actor.for_user(alice)
    services.confirm_group(actor, batch.group)
    again = services.create_batch(actor, mastercard, bmo_bank_csv)
    url = again.group.get_absolute_url()
    response = client_alice.get(url)
    ticks = [include.initial for _, include, _, _ in response.context["files"][0].rows]
    assert ticks == [False] * again.row_count
    page = response.content.decode()
    assert "in both accounts the same money would count twice" in page
    assert reverse("import_undo", kwargs={"pk": batch.pk}) in page
    services.undo_batch(actor, batch)
    page = client_alice.get(url)
    assert all(include.initial for _, include, _, _ in page.context["files"][0].rows)
    assert b"start unticked" not in page.content


def test_a_file_waiting_for_another_account_says_its_rows_are_ticked(
    client_alice, alice, batch, mastercard, bmo_bank_csv
):
    again = services.create_batch(Actor.for_user(alice), mastercard, bmo_bank_csv)
    page = client_alice.get(again.group.get_absolute_url()).content.decode()
    assert "so they start ticked. Import it into one account only." in page


def test_discard(client_alice, batch):
    url = reverse("import_discard", kwargs={"pk": batch.pk})
    assert client_alice.get(url).status_code == 200
    response = client_alice.post(url)
    assert response.status_code == 302
    batch.refresh_from_db()
    assert batch.status == BatchStatus.DISCARDED


def test_undo(client_alice, alice, batch):
    services.confirm_batch(Actor.for_user(alice), batch)
    url = reverse("import_undo", kwargs={"pk": batch.pk})
    assert b"Undo import" in client_alice.get(url).content
    client_alice.post(url)
    batch.refresh_from_db()
    assert batch.status == BatchStatus.UNDONE
    assert not Transaction.objects.exists()


def test_undo_before_confirming_shows_an_error(client_alice, batch):
    response = client_alice.post(reverse("import_undo", kwargs={"pk": batch.pk}), follow=True)
    assert b"Only an imported batch can be undone" in response.content
    batch.refresh_from_db()
    assert batch.status == BatchStatus.PARSED


def test_list_shows_only_own_batches(client, alice, bob, batch):
    client.force_login(bob)
    assert list(client.get(reverse("import_list")).context["object_list"]) == []
    client.force_login(alice)
    assert list(client.get(reverse("import_list")).context["object_list"]) == [batch]


def test_the_list_puts_waiting_files_first_and_folds_old_ones(client_alice, alice, batch, chequing):
    actor = Actor.for_user(alice)
    services.confirm_group(actor, batch.group)
    for day in range(1, 11):
        line = f"'500000',DEBIT,202609{day:02},-{day}.00,[PR]PIZZA NOVA"
        header = "First Bank Card,Transaction Type,Date Posted, Transaction Amount,Description"
        each = services.create_batch(actor, chequing, f"{header}\r\n{line}\r\n".encode())
        if day > 1:
            services.confirm_group(actor, each.group)
    page = client_alice.get(reverse("import_list"))
    assert [each.first_date.day for each in page.context["waiting"]] == [1]
    assert (len(page.context["recent"]), len(page.context["older"])) == (8, 2)
    html = page.content.decode()
    assert "2 older imports" in html and "Oct 1 to Oct 6, 2026" in html
    assert "2026-" not in html


def test_imported_transaction_links_to_its_import(client_alice, alice, batch):
    services.confirm_batch(Actor.for_user(alice), batch)
    transaction = Transaction.objects.first()
    response = client_alice.get(transaction.get_absolute_url())
    assert batch.get_absolute_url().encode() in response.content


# --- several files in one review ---


def upload_file(client, account, data, group="", name="statement.csv"):
    return client.post(
        reverse("import_upload_file"),
        {
            "account": account.pk,
            "group": group,
            "file": SimpleUploadedFile(name, data, "text/csv"),
        },
    )


def test_upload_file_answers_in_json(
    client_alice, chequing, mastercard, bmo_bank_csv, cibc_credit_card_csv
):
    first = upload_file(client_alice, chequing, bmo_bank_csv).json()
    second = upload_file(client_alice, mastercard, cibc_credit_card_csv, first["group"]).json()
    assert first["rows"] == 6 and first["layout"] == "BMO bank account CSV"
    assert second["group"] == first["group"]
    group = ImportBatch.objects.first().group
    assert second["review_url"] == group.get_absolute_url()
    assert group.batches.count() == 2


def test_upload_file_errors_in_json(client_alice, chequing):
    response = upload_file(client_alice, chequing, b"Date,Amount\n2026-10-01,1\n")
    assert response.status_code == 400
    assert "recognise" in response.json()["errors"][0]
    assert not ImportBatch.objects.exists()


def test_upload_file_is_post_only(client_alice):
    assert client_alice.get(reverse("import_upload_file")).status_code == 405


def test_upload_file_into_another_users_group_is_refused(client, bob, batch, cibc_bank_csv):
    from apps.banking import services as banking

    bobs = banking.create_account(Actor.for_user(bob), name="Bob's", type="chequing")
    client.force_login(bob)
    response = upload_file(client, bobs, cibc_bank_csv, str(batch.group.pk))
    assert response.status_code == 400
    assert batch.group.batches.count() == 1
    assert not ImportBatch.objects.filter(user=bob).exists()


def test_upload_page_can_add_to_an_earlier_review(
    client_alice, batch, mastercard, cibc_credit_card_csv
):
    url = reverse("import_upload") + f"?group={batch.group.pk}"
    page = client_alice.get(url)
    assert page.context["form"].initial == {"group": batch.group.pk}
    response = client_alice.post(
        url,
        {
            "account": mastercard.pk,
            "group": batch.group.pk,
            "file": SimpleUploadedFile("card.csv", cibc_credit_card_csv, "text/csv"),
        },
    )
    assert response.url == batch.group.get_absolute_url()
    assert batch.group.batches.count() == 2


def test_upload_page_with_another_users_group_is_a_404(client, bob, batch):
    client.force_login(bob)
    url = reverse("import_upload") + f"?group={batch.group.pk}"
    assert client.get(url).status_code == 404


def test_upload_page_has_the_multi_file_picker(client_alice, chequing):
    page = client_alice.get(reverse("import_upload"))
    assert b'x-data="importUpload"' in page.content
    assert b"js/imports.js" in page.content
    assert b'<script type="application/json">' in page.content
    assert page.context["accounts"] == [{"id": str(chequing.pk), "name": "Chequing"}]


@pytest.fixture
def card_batch(alice, mastercard, batch, cibc_credit_card_csv):
    return services.create_batch(
        Actor.for_user(alice), mastercard, cibc_credit_card_csv, group=batch.group
    )


def test_group_review_shows_every_file(client_alice, batch, card_batch):
    page = client_alice.get(batch.group.get_absolute_url())
    assert [str(file.batch.account) for file in page.context["files"]] == [
        "Chequing",
        "Mastercard",  # its number is saved when the import is confirmed
    ]
    assert b"BMO bank account CSV" in page.content
    assert b"CIBC credit card CSV" in page.content
    assert b"4500********1234" not in page.content
    assert len(page.context["form"].batches()) == 2


def test_group_review_confirms_every_file(client_alice, batch, card_batch):
    data = {**review_data(batch), **review_data(card_batch)}
    response = client_alice.post(batch.group.get_absolute_url(), data, follow=True)
    assert b"Imported 10 transactions" in response.content
    assert Transaction.objects.count() == 10
    assert set(ImportBatch.objects.values_list("status", flat=True)) == {BatchStatus.COMMITTED}


def test_discarding_one_file_returns_to_the_review(client_alice, batch, card_batch):
    response = client_alice.post(reverse("import_discard", kwargs={"pk": card_batch.pk}))
    assert response.url == batch.group.get_absolute_url()
    response = client_alice.post(reverse("import_discard", kwargs={"pk": batch.pk}))
    assert response.url == batch.get_absolute_url()


def test_review_warns_when_the_bank_doesnt_match_the_account(client_alice, alice, cibc_bank_csv):
    from apps.banking import services as banking

    account = banking.create_account(
        Actor.for_user(alice), name="Everyday", type="chequing", institution_name="BMO"
    )
    batch = services.create_batch(Actor.for_user(alice), account, cibc_bank_csv)
    page = client_alice.get(batch.group.get_absolute_url())
    assert b"This looks like a CIBC file, but Everyday is at BMO" in page.content
