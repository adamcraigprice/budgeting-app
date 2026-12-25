"""The data export: everything a user owns as a streamed zip of CSVs, never anyone else's rows
and never a credential."""

import csv
import io
import zipfile
from datetime import UTC, date, datetime

import pytest
from allauth.account.models import EmailAddress
from allauth.mfa.totp.internal.auth import TOTP
from django.urls import reverse
from django.utils import timezone

from apps.ai import refs
from apps.ai.models import ChatMessage, Conversation, LLMCredential
from apps.banking.models import Account
from apps.budgets.models import FundKind, SinkingFund
from apps.core.fields import BlindIndexField
from apps.core.models import AuditEvent
from apps.imports.models import ImportGroup
from apps.plaid_sync.tests.conftest import CLIENT_ID, SECRET, make_credentials, make_item
from apps.transactions.models import Category, Transaction
from apps.users import export

pytestmark = pytest.mark.django_db

AI_KEY = "gsk_live_ai_key_never_exported_0001"
TOTP_SECRET = "JBSWY3DPEHPK3PXP"


def unzip(chunks):
    archive = zipfile.ZipFile(io.BytesIO(b"".join(chunks)))
    assert archive.testzip() is None
    return {name: archive.read(name).decode("utf-8-sig") for name in archive.namelist()}


def table(text):
    return list(csv.DictReader(io.StringIO(text)))


def seed(user, merchant="Pizza Nova", note="Split with Sam"):
    account = Account.objects.create(user=user, name=f"{user.email} chequing", type="chequing")
    category = Category.objects.filter(user=user, kind="expense").first()
    return Transaction.objects.create(
        user=user,
        account=account,
        date="2026-10-01",
        amount="-12.50",
        merchant_name=merchant,
        raw_description=f"POS {merchant.upper()} TORONTO",
        notes=note,
        category=category,
        kind="expense",
    )


def test_export_holds_the_users_rows_decrypted_with_names(alice):
    transaction = seed(alice)
    files = unzip(export.stream(alice))
    rows = table(files["transactions/transactions.csv"])
    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == str(transaction.pk)
    assert row["amount"] == "-12.50" and row["date"] == "2026-10-01"
    assert row["raw_description"] == "POS PIZZA NOVA TORONTO" and row["notes"] == "Split with Sam"
    assert row["account_id"] == str(transaction.account_id)
    assert row["account_name"] == "alice@example.com chequing"
    assert row["category_name"] == transaction.category.name
    assert "user_id" not in row and "description_hash" not in row
    assert "alice@example.com" in files["README.txt"]
    assert table(files["banking/accounts.csv"])[0]["name"] == "alice@example.com chequing"


def test_an_exported_chat_has_the_names_its_page_shows(alice, bob):
    goal, theirs = (
        SinkingFund.objects.create(
            user=user,
            kind=FundKind.GOAL,
            name=name,
            target_amount="900.00",
            start_date=date(2026, 10, 1),
            target_date=date(2027, 6, 1),
        )
        for user, name in ((alice, "New laptop"), (bob, "Bob's boat"))
    )
    said = f"{refs.stand_in(goal)} is on track, {refs.stand_in(theirs)} isn't."
    ChatMessage.objects.create(
        user=alice,
        conversation=Conversation.objects.create(user=alice, title="Goals"),
        role="assistant",
        content=said,
    )
    [row] = table(unzip(export.stream(alice))["ai/chat_messages.csv"])
    assert row["content"] == "New laptop is on track, a deleted goal isn't."


def test_export_never_holds_another_users_rows(alice, bob):
    seed(alice)
    seed(bob, merchant="Bobs Secret Diner", note="bob-only-note")
    conversation = Conversation.objects.create(user=bob, title="bob chat title")
    ChatMessage.objects.create(
        user=bob, conversation=conversation, role="user", content="bob-only-question"
    )
    everything = "\n".join(unzip(export.stream(alice)).values())
    for leaked in ("Bobs Secret Diner", "bob-only", "bob@example.com", "bob chat title", "BOBS"):
        assert leaked not in everything
    assert "Pizza Nova" in everything
    assert "bob-only-question" in "\n".join(unzip(export.stream(bob)).values())


def test_export_covers_every_owned_model_and_empty_tables_keep_their_header(alice):
    files = unzip(export.stream(alice))
    for model in export.owned_models():
        text = files[export.file_name(model)]
        assert text.splitlines()[0].startswith("id,"), model
    # One file per model: no two models share a name.
    assert len({export.file_name(m) for m in export.owned_models()}) == len(export.owned_models())
    labels = {m._meta.label_lower for m in export.owned_models()}
    assert {"core.auditevent", "ai.llmcalllog", "ai.chatmessage", "insights.checkin"} <= labels
    assert table(files["budgets/budgets.csv"]) == []


def test_credentials_and_auth_secrets_are_never_exported(alice):
    credentials = make_credentials(alice)
    item = make_item(credentials)
    LLMCredential.objects.create(
        user=alice,
        provider="cloudflare",
        api_key=AI_KEY,
        account_id="cf-account-0001",
        validated_at=timezone.now(),
    )
    EmailAddress.objects.create(user=alice, email=alice.email, verified=True, primary=True)
    TOTP.activate(alice, TOTP_SECRET)
    files = unzip(export.stream(alice))
    everything = "\n".join(files.values())
    for secret in (CLIENT_ID, SECRET, item.access_token, AI_KEY, "cf-account-0001", TOTP_SECRET):
        assert secret not in everything
    assert alice.password not in everything
    # The rows themselves are there, without the secret columns.
    assert table(files["plaid_sync/plaid_items.csv"])[0]["institution_name"] == "Bank 1"
    assert "api_key" not in files["ai/llm_credentials.csv"].splitlines()[0]
    profile = dict(csv.reader(io.StringIO(files["account/profile.csv"])))
    assert profile["email"] == "alice@example.com" and profile["two_factor"] == "totp"
    assert profile["email_address"] == "alice@example.com (verified)"


def test_secret_fields_exist_and_credential_named_fields_are_listed():
    """A renamed secret can't silently start exporting, and a new field named like a
    credential must be put in SECRET_FIELDS (or renamed) on purpose."""
    models = {m._meta.label_lower: m for m in export.owned_models()}
    for label, names in export.SECRET_FIELDS.items():
        assert names <= {f.name for f in models[label]._meta.concrete_fields}, label
    for label, model in models.items():
        if model._meta.app_label == "testapp":
            continue
        for field in export.exported_fields(model):
            assert not export.looks_secret(field), f"{label}.{field.name}"
            assert not isinstance(field, BlindIndexField)


def test_text_cells_cannot_be_formulas_but_amounts_stay_numbers(alice):
    seed(alice, merchant="=HYPERLINK(evil)", note="+1 for the team")
    row = table(unzip(export.stream(alice))["transactions/transactions.csv"])[0]
    assert row["merchant_name"] == "'=HYPERLINK(evil)" and row["notes"] == "'+1 for the team"
    assert row["amount"] == "-12.50"


def test_cells():
    from datetime import date
    from decimal import Decimal

    assert export.cell(None) == "" and export.cell(True) == "true" and export.cell(False) == "false"
    assert (
        export.cell(Decimal("-3.10")) == "-3.10" and export.cell(date(2026, 1, 2)) == "2026-01-02"
    )
    assert export.cell({"a": [1, "é"]}) == '{"a": [1, "é"]}'
    assert export.cell("-oops") == "'-oops" and export.cell("@x") == "'@x"


def test_rows_are_paged_oldest_first_without_gaps_or_repeats(alice, monkeypatch):
    monkeypatch.setattr(export, "PAGE_SIZE", 3)
    monkeypatch.setattr(export, "CSV_BATCH", 2)
    account = Account.objects.create(user=alice, name="Chequing", type="chequing")
    made = [
        Transaction.objects.create(
            user=alice,
            account=account,
            date="2026-10-01",
            amount=f"-{n}.00",
            merchant_name=f"Shop {n}",
            kind="expense",
        )
        for n in range(1, 11)
    ]
    # Ties on created_at fall back to the key.
    Transaction.objects.filter(pk__in=[t.pk for t in made[:7]]).update(
        created_at=made[0].created_at
    )
    rows = table(unzip(export.stream(alice))["transactions/transactions.csv"])
    assert sorted(r["id"] for r in rows) == sorted(str(t.pk) for t in made)
    assert len(rows) == 10
    assert [r["merchant_name"] for r in rows[-3:]] == ["Shop 8", "Shop 9", "Shop 10"]


def test_the_zip_arrives_in_pieces(alice, monkeypatch):
    monkeypatch.setattr(export, "CSV_BATCH", 1)
    for n in range(5):
        seed(alice, merchant=f"Shop {n}")
    chunks = list(export.stream(alice))
    assert len(chunks) > 5
    assert len(table(unzip(chunks)["transactions/transactions.csv"])) == 5


def test_export_view_streams_a_zip_and_audits(client, alice, bob):
    seed(alice)
    seed(bob, merchant="Bobs Secret Diner")
    client.force_login(alice)
    assert client.get(reverse("data_export")).status_code == 405
    response = client.post(reverse("data_export"))
    assert response.status_code == 200 and response.streaming
    assert response["Content-Type"] == "application/zip"
    assert response["Content-Disposition"].startswith('attachment; filename="budget-export-')
    assert response["Cache-Control"] == "no-store"
    files = unzip(response.streaming_content)
    assert "Pizza Nova" in files["transactions/transactions.csv"]
    assert "Bobs" not in "\n".join(files.values())
    event = AuditEvent.objects.get(user=alice, action="export")
    assert event.actor_type == "user" and event.object_type == "users.user"
    assert not AuditEvent.objects.filter(user=bob, action="export").exists()


def test_export_needs_a_sign_in(client, alice):
    response = client.post(reverse("data_export"))
    assert response.status_code == 302 and "/accounts/login/" in response.url
    assert not AuditEvent.objects.filter(action="export").exists()


def test_record_export_for_another_user_is_denied(alice, bob):
    from django.core.exceptions import PermissionDenied

    from apps.core.audit import Actor

    with pytest.raises(PermissionDenied):
        export.record_export(Actor.for_user(bob), user=alice)


def test_your_data_page(client, alice):
    client.force_login(alice)
    page = client.get(reverse("your_data")).content.decode()
    assert "Download my data" in page and reverse("account_delete") in page
    assert reverse("your_data") in client.get(reverse("settings")).content.decode()


def test_a_failure_partway_is_logged_safely_and_leaves_a_broken_zip(alice, monkeypatch, caplog):
    seed(alice)
    real = export.model_rows

    def rows(model, user):
        if model._meta.label_lower == "transactions.transaction":
            raise RuntimeError("secret detail from the database")
        return real(model, user)

    monkeypatch.setattr(export, "model_rows", rows)
    with caplog.at_level("ERROR", logger="apps.users.export"):
        chunks = list(export.stream(alice))

    assert chunks  # the first files went out before the failure
    with pytest.raises(zipfile.BadZipFile):
        zipfile.ZipFile(io.BytesIO(b"".join(chunks)))
    [record] = caplog.records
    assert record.getMessage() == "Data export failed partway; the download was cut short."
    assert record.exc_info[0] is RuntimeError


def test_a_client_hanging_up_is_not_logged(alice, caplog, monkeypatch):
    monkeypatch.setattr(export, "CSV_BATCH", 1)
    seed(alice)
    chunks = export.stream(alice)
    next(chunks)
    with caplog.at_level("ERROR", logger="apps.users.export"):
        chunks.close()
    assert caplog.records == []


def test_a_download_made_in_the_evening_has_that_days_date(alice):
    """After 7 p.m. in Toronto it's already tomorrow in UTC (ISSUE-805)."""
    evening = datetime(2026, 12, 25, 3, 30, tzinfo=UTC)
    assert export.zip_name(evening) == "budget-export-2026-12-24.zip"
    assert "Exported 2026-12-24 22:30 EST" in unzip(export.stream(alice, now=evening))["README.txt"]
    batch = ImportGroup(user=alice, created_at=evening)
    assert str(batch) == "Import of 2026-12-24 22:30"
