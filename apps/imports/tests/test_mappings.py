"""Column mappings for CSV layouts no built-in parser recognises."""

from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.imports import parsers, services
from apps.imports.forms import MappingForm
from apps.imports.models import ColumnMapping, ImportBatch, Parser
from apps.imports.parsers.mapped import header_hash


def csv_bytes(*lines):
    return "\r\n".join(lines).encode()


HEADER_FILE = csv_bytes(
    "Posted On,Details,Withdrawals,Deposits,Running Balance",
    "09/28/2026,PIZZA NOVA 4500123412341234,45.67,,1000.00",
    "09/29/2026,PAYROLL ACME,,2345.10,3345.10",
    "09/30/2026,COFFEE,4.50,,3340.60",
)
HEADER_MAPPING = {
    "date_column": 0,
    "date_format": "%m/%d/%Y",
    "description_column": 1,
    "amount_style": "debit_credit",
    "amount_column": None,
    "debit_column": 2,
    "credit_column": 3,
    "currency_column": None,
}
HEADERLESS_FILE = csv_bytes(
    "30 Sep 2026,COFFEE,-4.50,CAD",
    "01 Oct 2026,REFUND SHOP,12.00,CAD",
)
HEADERLESS_MAPPING = {
    "date_column": 0,
    "date_format": "%d %b %Y",
    "description_column": 1,
    "amount_style": "negative_out",
    "amount_column": 2,
    "debit_column": None,
    "credit_column": None,
    "currency_column": 3,
    "balance_column": None,
    "names": ["Date", "What", "Amount", "Currency"],
}


@pytest.fixture
def client_alice(client, alice):
    client.force_login(alice)
    return client


@pytest.fixture
def mapped_batch(alice, chequing):
    return services.create_batch(
        Actor.for_user(alice), chequing, HEADER_FILE, mapping=HEADER_MAPPING
    )


# --- Preview of an unknown file ---


def test_unknown_file_raises_with_a_preview():
    with pytest.raises(parsers.UnknownLayout) as raised:
        parsers.parse(HEADER_FILE)
    preview = raised.value.preview
    assert preview.has_header
    assert preview.names == ["Posted On", "Details", "Withdrawals", "Deposits", "Running Balance"]
    assert preview.header_hash == header_hash(HEADER_FILE.decode().splitlines()[0].split(","))
    # Samples have identifiers stripped before they're shown.
    assert preview.samples[1] == ["PIZZA NOVA", "PAYROLL ACME", "COFFEE"]
    assert preview.samples[3] == ["2345.10"]


def test_preview_skips_a_title_line_before_the_header():
    data = csv_bytes("Statement for you", "", "Date,Memo,Amount", "2026-10-01,COFFEE,-4.50")
    preview = parsers.preview_of(data)
    assert preview.names == ["Date", "Memo", "Amount"]


def test_preview_of_a_file_with_no_header_names_columns_by_number():
    preview = parsers.preview_of(HEADERLESS_FILE)
    assert not preview.has_header
    assert preview.header_hash == ""
    assert preview.names == ["Column 1", "Column 2", "Column 3", "Column 4"]
    assert preview.samples[0] == ["30 Sep 2026", "01 Oct 2026"]


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"just a title\n",
        csv_bytes("A title", "2026-10-01,COFFEE,-4.50"),  # rows, but no header to match later
        csv_bytes(*([""] * 25), "Date,Memo,Amount", "2026-10-01,COFFEE,-4.50"),
    ],
)
def test_files_with_nothing_to_map_are_refused(data):
    with pytest.raises(ValidationError, match="recognise") as raised:
        parsers.parse(data)
    assert not isinstance(raised.value, parsers.UnknownLayout)


def test_guess_from_header_names():
    guess = parsers.preview_of(HEADER_FILE).guess()
    assert guess == {
        "date_column": 0,
        "date_format": "%m/%d/%Y",
        "description_column": 1,
        "amount_style": "debit_credit",
        "debit_column": 2,
        "credit_column": 3,
        "balance_column": 4,
    }


def test_guess_from_an_amount_header():
    data = csv_bytes("Date,Memo,Amount,Currency", "2026-10-01,COFFEE,-4.50,CAD")
    guess = parsers.preview_of(data).guess()
    assert guess["amount_column"] == 2
    assert guess["amount_style"] == "negative_out"
    assert guess["currency_column"] == 3
    assert guess["date_format"] == "%Y-%m-%d"


def test_guess_from_values_with_no_header():
    guess = parsers.preview_of(HEADERLESS_FILE).guess()
    assert guess["date_column"] == 0
    assert guess["date_format"] == "%d %b %Y"
    assert guess["description_column"] == 1
    assert guess["amount_column"] == 2


# --- Reading with a mapping ---


def make_mapping(user, data, values):
    values = dict(values)
    names = values.pop("names", None)
    preview = parsers.preview_of(data)
    mapping = ColumnMapping(
        user=user,
        has_header=preview.has_header,
        header_hash=preview.header_hash,
        column_count=preview.column_count,
        **values,
    )
    mapping.names = names or preview.names
    mapping.full_clean()
    mapping.save()
    return mapping


@pytest.mark.parametrize(
    "style, column, amounts",
    [
        ("negative_out", 2, [Decimal("-4.50"), Decimal("12.00")]),
        ("positive_out", 2, [Decimal("4.50"), Decimal("-12.00")]),
    ],
)
def test_one_amount_column(alice, style, column, amounts):
    data = csv_bytes("When,What,Value", "2026-09-30,COFFEE,-4.50", "2026-10-01,REFUND,12.00")
    mapping = make_mapping(
        alice,
        data,
        {
            "date_column": 0,
            "date_format": "%Y-%m-%d",
            "description_column": 1,
            "amount_style": style,
            "amount_column": column,
        },
    )
    result = parsers.parse(data, mappings=[mapping])
    assert result.layout.mapping_id == mapping.pk
    assert [row.amount for row in result.rows] == amounts


def test_debit_and_credit_columns(alice):
    mapping = make_mapping(alice, HEADER_FILE, HEADER_MAPPING)
    result = parsers.parse(HEADER_FILE, mappings=[mapping])
    assert [(row.date, row.amount) for row in result.rows] == [
        (date(2026, 9, 28), Decimal("-45.67")),
        (date(2026, 9, 29), Decimal("2345.10")),
        (date(2026, 9, 30), Decimal("-4.50")),
    ]


def test_debit_written_as_negative_is_still_money_out(alice):
    data = csv_bytes("Date,Memo,Out,In", "2026-10-01,COFFEE,-4.50,0.00")
    mapping = make_mapping(
        alice,
        data,
        {**HEADER_MAPPING, "date_format": "%Y-%m-%d"},
    )
    assert parsers.parse(data, mappings=[mapping]).rows[0].amount == Decimal("-4.50")


def test_lines_that_dont_fit_are_skipped(alice):
    data = csv_bytes(*HEADER_FILE.decode().splitlines(), "Total,,50.17,2345.10,")
    mapping = make_mapping(alice, data, HEADER_MAPPING)
    result = parsers.parse(data, mappings=[mapping])
    assert len(result.rows) == 3
    assert result.skipped == 1


def test_a_header_mapping_matches_however_the_header_is_spaced(alice):
    mapping = make_mapping(alice, HEADER_FILE, HEADER_MAPPING)
    lines = HEADER_FILE.decode().splitlines()
    respaced = csv_bytes(
        ' "posted on" , DETAILS,Withdrawals,Deposits,Running   Balance,', *lines[1:]
    )
    assert parsers.parse(respaced, mappings=[mapping]).layout.mapping_id == mapping.pk


def test_a_headerless_mapping_matches_by_the_first_lines_shape(alice):
    mapping = make_mapping(alice, HEADERLESS_FILE, HEADERLESS_MAPPING)
    result = parsers.parse(HEADERLESS_FILE, mappings=[mapping])
    assert [row.currency for row in result.rows] == ["CAD", "CAD"]
    # Another column count, or no date where it expects one, isn't this layout.
    for other in (
        csv_bytes("30 Sep 2026,COFFEE,-4.50"),
        csv_bytes("2026-09-30,COFFEE,-4.50,CAD"),
    ):
        with pytest.raises(ValidationError):
            parsers.parse(other, mappings=[mapping])


def test_built_in_layouts_win_over_mappings(alice, bmo_bank_csv):
    lines = bmo_bank_csv.decode().splitlines()
    header = next(line for line in lines if "Date Posted" in line)
    mapping = make_mapping(
        alice,
        csv_bytes(header, "'1',DEBIT,20261001,-1.00,COFFEE"),
        {
            "date_column": 2,
            "date_format": "%Y%m%d",
            "description_column": 4,
            "amount_style": "positive_out",
            "amount_column": 3,
        },
    )
    assert parsers.parse(bmo_bank_csv, mappings=[mapping]).layout.name == "bmo_bank"


# --- Model rules ---


def mapping_with(**fields):
    mapping = ColumnMapping(
        has_header=True,
        header_hash="h",
        column_count=3,
        date_column=0,
        date_format="%Y-%m-%d",
        description_column=1,
        amount_style="negative_out",
        amount_column=2,
    )
    mapping.names = ["A", "B", "C"]
    for name, value in fields.items():
        setattr(mapping, name, value)
    return mapping


@pytest.mark.parametrize(
    "fields, field",
    [
        ({"amount_column": None}, "amount_column"),
        ({"amount_style": "debit_credit", "debit_column": 2}, "credit_column"),
        ({"amount_column": 3}, "amount_column"),
        ({"description_column": 0}, "description_column"),
        ({"currency_column": 2}, "currency_column"),
        ({"column_names": '["A", "B"]'}, "column_names"),
        ({"column_names": '["A", "B", "Acct 123456789"]'}, "column_names"),
        ({"header_hash": ""}, "header_hash"),
    ],
)
def test_mapping_rules(fields, field):
    with pytest.raises(ValidationError) as raised:
        mapping_with(**fields).clean()
    assert field in raised.value.message_dict


def test_unused_amount_columns_are_cleared():
    mapping = mapping_with(debit_column=2, amount_column=None)
    mapping.amount_style = "debit_credit"
    mapping.credit_column = 0
    with pytest.raises(ValidationError):
        mapping.clean()  # column 0 is already the date
    mapping = mapping_with(debit_column=1)
    mapping.description_column = 1
    mapping.clean()
    assert mapping.debit_column is None


def test_column_names_are_encrypted_at_rest(alice):
    from django.db import connection

    mapping = make_mapping(alice, HEADER_FILE, HEADER_MAPPING)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT column_names FROM imports_columnmapping WHERE id = %s", [mapping.pk.hex]
        )
        stored = cursor.fetchone()[0]
    assert "Details" not in stored


# --- Services ---


def test_create_batch_with_a_mapping_saves_it(alice, mapped_batch):
    mapping = ColumnMapping.objects.get()
    assert mapping.user == alice
    assert mapping.has_header
    assert mapping.names[:2] == ["Posted On", "Details"]
    assert mapped_batch.parser == Parser.COLUMN_MAPPING
    assert mapped_batch.mapping == mapping
    assert mapped_batch.bank == ""
    assert not mapped_batch.bank_differs_from_account()
    rows = list(mapped_batch.rows.all())
    assert [row.amount for row in rows] == [Decimal("-45.67"), Decimal("2345.10"), Decimal("-4.50")]
    assert "4500123412341234" not in rows[0].raw_description
    event = AuditEvent.objects.get(object_type="imports.columnmapping")
    assert event.action == "create"
    assert event.changes["column_names"] == {"changed": True}


def test_the_next_file_in_that_layout_uses_the_saved_mapping(alice, chequing, mapped_batch):
    batch = services.create_batch(Actor.for_user(alice), chequing, HEADER_FILE)
    assert batch.mapping == mapped_batch.mapping
    assert batch.row_count == 3


def test_mapping_the_same_header_again_updates_the_mapping(alice, chequing, mapped_batch):
    services.create_batch(
        Actor.for_user(alice),
        chequing,
        HEADER_FILE,
        mapping={**HEADER_MAPPING, "debit_column": 3, "credit_column": 2},
    )
    assert ColumnMapping.objects.count() == 1
    assert ColumnMapping.objects.get().debit_column == 3


def test_a_headerless_mapping_keeps_the_users_names(alice, chequing):
    batch = services.create_batch(
        Actor.for_user(alice), chequing, HEADERLESS_FILE, mapping=HEADERLESS_MAPPING
    )
    assert not batch.mapping.has_header
    assert batch.mapping.names == ["Date", "What", "Amount", "Currency"]
    again = services.create_batch(Actor.for_user(alice), chequing, HEADERLESS_FILE)
    assert again.mapping == batch.mapping


def test_a_mapping_that_reads_no_rows_is_not_saved(alice, chequing):
    with pytest.raises(ValidationError, match="No transactions could be read"):
        services.create_batch(
            Actor.for_user(alice),
            chequing,
            HEADER_FILE,
            mapping={**HEADER_MAPPING, "date_format": "%Y-%m-%d"},
        )
    assert not ColumnMapping.objects.exists()
    assert not ImportBatch.objects.exists()


def test_a_mapping_whose_rows_are_in_another_currency_is_not_saved(alice, chequing):
    data = HEADERLESS_FILE.replace(b"CAD", b"USD")
    with pytest.raises(ValidationError, match="USD"):
        services.create_batch(Actor.for_user(alice), chequing, data, mapping=HEADERLESS_MAPPING)
    assert not ColumnMapping.objects.exists()


def test_another_users_mapping_is_never_used(alice, bob, chequing, mapped_batch):
    from apps.banking import services as banking

    bobs = banking.create_account(Actor.for_user(bob), name="Bob's", type="chequing")
    with pytest.raises(parsers.UnknownLayout):
        services.create_batch(Actor.for_user(bob), bobs, HEADER_FILE)


def test_update_and_delete_mapping(alice, bob, mapped_batch):
    mapping = mapped_batch.mapping
    with pytest.raises(PermissionDenied):
        services.update_mapping(Actor.for_user(bob), mapping, date_format="%d/%m/%Y")
    with pytest.raises(PermissionDenied):
        services.delete_mapping(Actor.for_user(bob), mapping)
    services.update_mapping(Actor.for_user(alice), mapping, date_format="%d/%m/%Y")
    assert ColumnMapping.objects.get().date_format == "%d/%m/%Y"
    services.delete_mapping(Actor.for_user(alice), mapping)
    assert not ColumnMapping.objects.exists()
    mapped_batch.refresh_from_db()
    assert mapped_batch.mapping is None


def test_update_renames_only_headerless_columns(alice, chequing, mapped_batch):
    header_mapping = mapped_batch.mapping
    services.update_mapping(Actor.for_user(alice), header_mapping, names=["x"] * 5)
    assert ColumnMapping.objects.get(pk=header_mapping.pk).names[0] == "Posted On"
    batch = services.create_batch(
        Actor.for_user(alice), chequing, HEADERLESS_FILE, mapping=HEADERLESS_MAPPING
    )
    services.update_mapping(
        Actor.for_user(alice), batch.mapping, names=["Day", "Shop", "Total", "Money"]
    )
    assert ColumnMapping.objects.get(pk=batch.mapping.pk).names[1] == "Shop"


# --- Form ---


def form_data(values):
    data = {"mapping": "1"}
    for name, value in values.items():
        if name == "names":
            data.update({f"map-name_{i}": n for i, n in enumerate(value)})
        elif value is not None:
            data[f"map-{name}"] = str(value)
    return data


def test_form_turns_the_post_into_mapping_values():
    preview = parsers.preview_of(HEADERLESS_FILE)
    form = MappingForm.for_preview(preview, form_data(HEADERLESS_MAPPING))
    assert form.is_valid(), form.errors
    assert form.mapping_values() == HEADERLESS_MAPPING


def test_form_reports_the_models_rules_on_its_fields():
    preview = parsers.preview_of(HEADER_FILE)
    form = MappingForm.for_preview(
        preview, form_data({**HEADER_MAPPING, "credit_column": 1, "debit_column": None})
    )
    assert not form.is_valid()
    assert "credit_column" in form.errors
    assert "debit_column" in form.errors


def test_form_refuses_a_column_the_file_doesnt_have():
    preview = parsers.preview_of(HEADER_FILE)
    form = MappingForm.for_preview(preview, form_data({**HEADER_MAPPING, "debit_column": 9}))
    assert "debit_column" in form.errors


# --- Views ---


def upload(client, account, data, url="import_upload", **extra):
    return client.post(
        reverse(url),
        {"account": account.pk, "file": SimpleUploadedFile("s.csv", data, "text/csv"), **extra},
    )


def test_upload_page_maps_a_file_without_javascript(client_alice, chequing):
    first = upload(client_alice, chequing, HEADER_FILE)
    assert first.status_code == 200
    form = first.context["mapping_form"]
    assert form.initial["debit_column"] == 2
    assert b"PIZZA NOVA" in first.content
    assert b"4500123412341234" not in first.content
    response = upload(client_alice, chequing, HEADER_FILE, **form_data(HEADER_MAPPING))
    batch = ImportBatch.objects.get()
    assert response.status_code == 302
    assert response.url == batch.group.get_absolute_url()
    review = client_alice.get(response.url)
    assert b"your column mapping" in review.content


def test_upload_page_shows_a_bad_mapping_again(client_alice, chequing):
    response = upload(
        client_alice,
        chequing,
        HEADER_FILE,
        **form_data({**HEADER_MAPPING, "date_format": "%Y-%m-%d"}),
    )
    assert response.status_code == 200
    assert "No transactions could be read" in str(response.context["mapping_form"].errors)
    assert not ColumnMapping.objects.exists()


def test_upload_file_answers_with_the_mapping_form(client_alice, chequing):
    response = upload(client_alice, chequing, HEADERLESS_FILE, url="import_upload_file", panel="3")
    assert response.status_code == 400
    answer = response.json()
    assert "recognise" in answer["errors"][0]
    assert 'name="map-name_0"' in answer["mapping_html"]
    assert 'id="id_map3_map-date_column"' in answer["mapping_html"]
    # Several files' forms share the page's <form>: same-named radios would be one group.
    assert 'type="radio"' not in answer["mapping_html"]
    response = upload(
        client_alice,
        chequing,
        HEADERLESS_FILE,
        url="import_upload_file",
        **form_data(HEADERLESS_MAPPING),
    )
    assert response.status_code == 200
    assert response.json()["layout"] == "Read with your column mapping"
    assert response.json()["rows"] == 2


def test_upload_file_answers_with_errors_on_a_bad_mapping(client_alice, chequing):
    data = form_data({**HEADERLESS_MAPPING, "names": ["Date", "Acct 123456789", "A", "C"]})
    response = upload(client_alice, chequing, HEADERLESS_FILE, url="import_upload_file", **data)
    assert response.status_code == 400
    assert "Check the columns" in response.json()["errors"][0]
    assert "account or card numbers" in response.json()["mapping_html"]


def test_list_shows_only_own_mappings(client, alice, bob, mapped_batch):
    client.force_login(bob)
    assert list(client.get(reverse("column_mapping_list")).context["object_list"]) == []
    client.force_login(alice)
    response = client.get(reverse("column_mapping_list"))
    assert list(response.context["object_list"]) == [mapped_batch.mapping]
    assert b"Withdrawals" in response.content


def test_edit_a_mapping(client_alice, mapped_batch):
    url = reverse("column_mapping_update", kwargs={"pk": mapped_batch.mapping.pk})
    page = client_alice.get(url)
    assert page.status_code == 200
    assert page.context["form"].initial["date_format"] == "%m/%d/%Y"
    response = client_alice.post(url, form_data({**HEADER_MAPPING, "date_format": "%d/%m/%Y"}))
    assert response.status_code == 302
    assert ColumnMapping.objects.get().date_format == "%d/%m/%Y"
    bad = client_alice.post(url, form_data({**HEADER_MAPPING, "credit_column": 2}))
    assert bad.status_code == 200
    assert "credit_column" in bad.context["form"].errors


def test_edit_renames_headerless_columns(client_alice, alice, chequing):
    batch = services.create_batch(
        Actor.for_user(alice), chequing, HEADERLESS_FILE, mapping=HEADERLESS_MAPPING
    )
    url = reverse("column_mapping_update", kwargs={"pk": batch.mapping.pk})
    names = ["Day", "Shop", "Total", "Money"]
    response = client_alice.post(url, form_data({**HEADERLESS_MAPPING, "names": names}))
    assert response.status_code == 302
    assert ColumnMapping.objects.get().names == names


def test_delete_a_mapping(client_alice, mapped_batch):
    url = reverse("column_mapping_delete", kwargs={"pk": mapped_batch.mapping.pk})
    assert client_alice.get(url).status_code == 200
    assert client_alice.post(url).status_code == 302
    assert not ColumnMapping.objects.exists()
    assert ImportBatch.objects.filter(pk=mapped_batch.pk).exists()
