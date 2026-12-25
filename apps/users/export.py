"""The data export: everything the app holds about a user, as a zip of CSV files.

Built generically, so a new model is exported the day it exists: every `OwnedModel` gets one
CSV with every stored field, encrypted fields decrypted for their owner. Three things are left
out on purpose: credentials (`SECRET_FIELDS`), blind indexes (HMACs that mean nothing outside
the server) and the password and 2FA secrets. The zip is written straight into the response in
small pieces (`stream`), never to disk and never whole in memory, so its size isn't bound by
Vercel's response cap.
"""

import csv
import io
import json
import logging
import zipfile
from datetime import date, datetime
from itertools import batched

from allauth.account.models import EmailAddress
from allauth.mfa.models import Authenticator
from django.apps import apps
from django.db.models import Q
from django.utils import timezone

from apps.core import audit
from apps.core import services as core_services
from apps.core.fields import BlindIndexField
from apps.core.models import OwnedModel

from .models import Invite

logger = logging.getLogger(__name__)

# Credentials never leave the server, not even to their owner: an export file sits in a
# downloads folder, and each of these can be read from the provider's own dashboard.
SECRET_FIELDS = {
    "plaid_sync.plaidcredentials": {"client_id", "secret"},
    "plaid_sync.plaiditem": {"access_token"},
    "ai.llmcredential": {"api_key", "account_id"},
}
PAGE_SIZE = 1000
CSV_BATCH = 200
# A cell starting with one of these is a formula to Excel and Sheets.
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")

README = """\
Your Budget data export
=======================
Exported {when} for {email}.

This zip holds everything the app stores about you, one CSV file per kind of data, in a
folder per part of the app. Every file opens in Excel, Numbers or Google Sheets. A file with
only a header row means the app holds nothing of that kind.

Reading the files
- Money: negative amounts are money out, positive are money in. Debt balances are the
  positive amount owed. Every amount has a currency column (CAD or USD).
- Dates and times are ISO 8601; times in the files are UTC.
- "id" columns identify a row. A column ending in "_id" points at the row with that id in
  another file; where that row has a name, a "_name" column next to it shows it.
- Fields the app stores encrypted (descriptions, notes, names, chat messages) are decrypted
  here, so treat this file like a bank statement.
- Text that starts with =, +, - or @ has a ' in front so spreadsheets don't run it as a formula.

Not in the export
- Your password, your two-factor secret and recovery codes.
- Your Plaid keys and bank access tokens, and your AI provider keys. They can be read from
  the provider's own dashboard.
- Full account, card, transit or institution numbers: the app never stored them.

account/profile.csv has your sign-in email, when you joined and whether 2FA is on.
core/audit_events.csv is the log of every change made to your data, and who made it (you, the
AI through a proposal you confirmed, or the system).
"""


def owned_models():
    """Every user-owned model, in a stable order."""
    found = [m for m in apps.get_models() if issubclass(m, OwnedModel)]
    return sorted(found, key=lambda m: m._meta.label_lower)


def exported_fields(model):
    """The model's stored fields, minus the owner (it's you), blind indexes and secrets."""
    secret = SECRET_FIELDS.get(model._meta.label_lower, set())
    return [
        f
        for f in model._meta.concrete_fields
        if f.name != "user" and f.name not in secret and not isinstance(f, BlindIndexField)
    ]


def file_name(model):
    plural = str(model._meta.verbose_name_plural).lower().replace(" ", "_")
    return f"{model._meta.app_label}/{plural}.csv"


def record_export(actor, *, user=None):
    """Audits that the user's data was exported."""
    owner = user or actor.user
    core_services.check_can_write(actor, owner)
    return audit.record(actor, owner, "export", owner)


def cell(value):
    """One CSV cell. Only text gets the formula guard: a negative amount stays a number."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, dict | list):
        return json.dumps(value, default=str, ensure_ascii=False)
    if isinstance(value, str):
        return f"'{value}" if value.startswith(FORMULA_STARTS) else value
    return str(value)


def _pages(queryset):
    """Rows oldest first, a page at a time by (created_at, pk): no server-side cursor (Neon's
    pooler has none) and never the whole table in memory."""
    last = None
    while True:
        page = queryset.order_by("created_at", "pk")
        if last is not None:
            page = page.filter(Q(created_at__gt=last[0]) | Q(created_at=last[0], pk__gt=last[1]))
        rows = list(page[:PAGE_SIZE])
        yield from rows
        if len(rows) < PAGE_SIZE:
            return
        last = (rows[-1].created_at, rows[-1].pk)


def _name_lookups(model, user):
    """{field name: {pk: name}} for links to the user's own named rows (account, category)."""
    lookups = {}
    for field in exported_fields(model):
        related = field.related_model
        if not field.is_relation or not issubclass(related, OwnedModel):
            continue
        if any(f.name == "name" for f in related._meta.concrete_fields):
            lookups[field.name] = dict(related.objects.filter(user=user).values_list("pk", "name"))
    return lookups


# Columns written as the page shows them: a chat answer is stored with stand-ins for the names
# the AI isn't told (`ai.refs`).
AS_SHOWN = {("ai.ChatMessage", "content"): "shown"}


def model_rows(model, user):
    """The header row, then one row per object `user` owns."""
    fields = exported_fields(model)
    lookups = _name_lookups(model, user)
    header = []
    for field in fields:
        header.append(field.attname)
        if field.name in lookups:
            header.append(f"{field.name}_name")
    yield header
    for obj in _pages(model.objects.filter(user=user)):
        obj.user = user  # no query a row for it
        row = []
        for field in fields:
            value = getattr(obj, AS_SHOWN.get((model._meta.label, field.name), field.attname))
            row.append(cell(value))
            if field.name in lookups:
                row.append(cell(lookups[field.name].get(value)))
        yield row


def profile_rows(user):
    """What the auth tables hold: never the password hash or a 2FA secret."""
    yield ["field", "value"]
    yield ["email", cell(user.email)]
    yield ["joined", cell(user.date_joined)]
    yield ["last_sign_in", cell(user.last_login)]
    for address in EmailAddress.objects.filter(user=user).order_by("email"):
        state = "verified" if address.verified else "not verified"
        yield ["email_address", cell(f"{address.email} ({state})")]
    kinds = sorted(Authenticator.objects.filter(user=user).values_list("type", flat=True))
    yield ["two_factor", ", ".join(kinds) if kinds else "off"]
    invite = Invite.objects.filter(used_by=user).first()
    if invite:
        yield ["invite_used", cell(invite.used_at)]


def files(user):
    """(path in the zip, iterator of CSV rows) for everything held about `user`."""
    yield "account/profile.csv", profile_rows(user)
    for model in owned_models():
        yield file_name(model), model_rows(model, user)


class _Pipe:
    """What zipfile writes into: write-only and unseekable, so zipfile streams, and `take`
    hands over what has been written so far."""

    def __init__(self):
        self._chunks = []

    def write(self, data):
        self._chunks.append(bytes(data))
        return len(data)

    def flush(self):
        pass

    def take(self):
        data = b"".join(self._chunks)
        self._chunks.clear()
        return data


def _csv_bytes(rows):
    text = io.StringIO()
    csv.writer(text, lineterminator="\r\n").writerows(rows)
    return text.getvalue().encode()


def stream(user, *, now=None):
    """The zip, as an iterator of byte chunks for a StreamingHttpResponse.

    The status line went out with the first chunk, so a failure partway can't become an error
    page. It's logged here, through our safe log format (the WSGI server would print the
    exception's text), and the zip stops without its index: the download is plainly broken,
    never a valid file that is quietly missing data. A client that hangs up isn't an error."""
    try:
        yield from _zip_chunks(user, now)
    except Exception:
        logger.exception("Data export failed partway; the download was cut short.")


def _zip_chunks(user, now):
    when = now or timezone.now()
    pipe = _Pipe()
    with zipfile.ZipFile(pipe, "w", zipfile.ZIP_DEFLATED) as archive:
        readme = README.format(
            when=timezone.localtime(when).strftime("%Y-%m-%d %H:%M %Z"), email=user.email
        )
        archive.writestr("README.txt", readme)
        for path, rows in files(user):
            with archive.open(path, "w") as entry:
                entry.write(b"\xef\xbb\xbf")  # a BOM, so Excel reads UTF-8
                for batch in batched(rows, CSV_BATCH, strict=False):
                    entry.write(_csv_bytes(batch))
                    if data := pipe.take():
                        yield data
            if data := pipe.take():
                yield data
    yield pipe.take()


def zip_name(now=None):
    return f"budget-export-{timezone.localdate(now).isoformat()}.zip"


# A field named like a credential must be in SECRET_FIELDS (users/tests/test_export.py).
SECRET_ENDINGS = ("secret", "token", "api_key", "password", "client_id")


def looks_secret(field):
    return field.name.endswith(SECRET_ENDINGS)
