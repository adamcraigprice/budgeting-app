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
    assert response.url == batch.get_absolute_url()
    page = client_alice.get(response.url)
    assert page.status_code == 200
    assert b"PIZZA NOVA" in page.content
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


def test_unrecognised_file_shows_an_error(client_alice, chequing):
    response = upload(client_alice, chequing, b"Date,Amount\n2026-10-01,1\n")
    assert response.status_code == 200
    assert "recognise" in str(response.context["form"].errors["file"])
    assert not ImportBatch.objects.exists()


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
    groceries = Category.objects.get(user=alice, name="Groceries")
    loblaws, payroll = rows["LOBLAWS 1234 TORONTO ON"], rows["PAYROLL DEPOSIT ACME CORP"]
    data = review_data(batch, **{f"category_{loblaws.pk}": str(groceries.pk)})
    del data[f"include_{payroll.pk}"]

    response = client_alice.post(batch.get_absolute_url(), data)

    assert response.status_code == 302
    batch.refresh_from_db()
    assert batch.status == BatchStatus.COMMITTED
    assert batch.committed_count == 5
    assert Transaction.objects.get(merchant_name__startswith="LOBLAWS").category == groceries
    page = client_alice.get(batch.get_absolute_url())
    assert b"Undo this import" in page.content


def test_confirm_rejects_another_users_category(client_alice, bob, batch):
    theirs = Category.objects.filter(user=bob).first() or Category.objects.create(
        user=bob, name="Theirs"
    )
    row = batch.rows.first()
    response = client_alice.post(
        batch.get_absolute_url(), review_data(batch, **{f"category_{row.pk}": str(theirs.pk)})
    )
    assert response.status_code == 200
    assert response.context["form"].errors
    assert not Transaction.objects.exists()


def test_confirming_a_committed_batch_does_nothing(client_alice, alice, batch):
    data = review_data(batch)
    services.confirm_batch(Actor.for_user(alice), batch)
    response = client_alice.post(batch.get_absolute_url(), data)
    assert response.status_code == 302
    assert Transaction.objects.count() == 6


def test_same_file_warning(client_alice, alice, batch, chequing, bmo_bank_csv):
    again = services.create_batch(Actor.for_user(alice), chequing, bmo_bank_csv)
    response = client_alice.get(again.get_absolute_url())
    assert b"uploaded this exact file before" in response.content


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


def test_imported_transaction_links_to_its_import(client_alice, alice, batch):
    services.confirm_batch(Actor.for_user(alice), batch)
    transaction = Transaction.objects.first()
    response = client_alice.get(transaction.get_absolute_url())
    assert batch.get_absolute_url().encode() in response.content
