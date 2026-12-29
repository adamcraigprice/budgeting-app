"""What every kind of proposal shares: the `Kind` base class, the argument schemas (money as
text, dates as YYYY-MM-DD, references) and the parsers and preview helpers the kinds use."""

import contextvars
import re
from contextlib import contextmanager
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.banking.models import Account
from apps.banking.models import Source as AccountSource
from apps.budgets.models import SinkingFund
from apps.budgets.periods import Period, Span
from apps.core import dates
from apps.core.money import Currency
from apps.planning.models import (
    ContributionRoom,
    IncomePeriod,
    RecurringExpense,
    Term,
    Trip,
    TuitionYear,
)
from apps.planning.schedule import Frequency
from apps.transactions.models import Category, CategoryKind, MerchantLabel, Transaction

from .. import scanner

# Months of payments a preview lists.
PREVIEW_MONTHS = 12
# Category names listed back to the model when it names one the user doesn't have.
MAX_CATEGORY_NAMES = 40

# The verbs a propose tool's name starts with: add a row, set a value (a budget), update a row,
# end one (an end date or archive) or delete one.
VERBS = ("add", "set", "update", "end", "delete")

AMOUNT = re.compile(r"^\d{1,12}(\.\d{1,2})?$")

MONEY = {
    "type": "string",
    "maxLength": 20,
    "description": 'CAD, digits with up to 2 decimals: "795.00".',
}
DATE = {"type": "string", "maxLength": 10, "description": "A date as YYYY-MM-DD."}
LABEL = {"type": "string", "minLength": 1, "maxLength": 80}
FREQUENCY = {
    "type": "string",
    "enum": list(Frequency.values),
    "description": "How often it's paid. semimonthly is twice a month, biweekly every 2 "
    "weeks, once a single payment on start_date.",
}


# The day a draft is made for (a chat turn's today), so a kind that reads what the app
# worked out for a day (the detected recurring charges) sees what the turn's read tools saw.
_DRAFT_DAY = contextvars.ContextVar("draft_day", default=None)


@contextmanager
def drafting_on(today):
    """Within it, `draft_day()` is `today` (None: the real today)."""
    token = _DRAFT_DAY.set(today)
    try:
        yield
    finally:
        _DRAFT_DAY.reset(token)


def draft_day():
    """The day the draft being made is for: the turn's today, else the real today."""
    return _DRAFT_DAY.get() or timezone.localdate()


def ref_property(tool):
    """The schema of a `ref` argument: an opaque reference from the read tool `tool`."""
    return {
        "type": "string",
        "maxLength": 20,
        "description": f'Its ref from {tool}, e.g. "goal-abcdefgh" (call {tool} first).',
    }


# How a warning ends when what it's about is there already.
SECOND_ONE = "Confirming adds a second one."


class ProposalError(Exception):
    """A propose call that can't become a proposal, or a proposal that can't be applied.
    `message` is fit to send back to the model and to show the user."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def parse_money(value):
    """An amount the model sent as text ("$1,450" or "795.00"), as Decimal; more than 0."""
    amount = parse_saved_money(value)
    if amount <= 0:
        raise ProposalError("Amounts must be more than 0.")
    return amount


def parse_saved_money(value):
    """An amount already saved: like `parse_money`, but $0 is fine."""
    text = value.strip().removeprefix("$").replace(",", "").strip()
    if not AMOUNT.match(text):
        raise ProposalError(
            "Amounts are CAD as digits with up to 2 decimals, like 795.00. Ask the user for "
            "the amount if they didn't give one."
        )
    return Decimal(text).quantize(Decimal("0.01"))


def parse_signed_money(value):
    """Like `parse_saved_money`, but a leading minus is allowed (an overcontribution)."""
    text = value.strip()
    negative = text.startswith("-")
    amount = parse_saved_money(text.removeprefix("-"))
    return -amount if negative else amount


def typed_name(value, what):
    """A name the user typed in chat (a goal's, a term's): the scanner checks it like chat
    text (and the model's validator refuses account numbers)."""
    name = value.strip()
    found = sorted({finding.kind for finding in scanner.scan_text(name)})
    if found:
        held = ", ".join(scanner.LABELS[kind] for kind in found)
        raise ProposalError(
            f"The {what}'s name looks like it holds a {held}. Use a short name without it, or "
            f"ask the user what to call the {what}."
        )
    return name


def parse_date(value, name):
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ProposalError(f"{name} must be a date as YYYY-MM-DD.") from None


def optional(arguments, name, parse, *extra):
    """`parse(arguments[name], *extra)`, or None when the argument is missing or empty."""
    value = arguments.get(name)
    return parse(value, *extra) if value else None


def expense_category(user, name):
    """The user's own active expense category called `name` (any case)."""
    choices = Category.objects.for_user(user).filter(kind=CategoryKind.EXPENSE, archived=False)
    found = [c for c in choices if c.name.casefold() == name.strip().casefold()]
    if not found:
        names = sorted(c.name for c in choices)[:MAX_CATEGORY_NAMES]
        raise ProposalError(
            f"There's no expense category called \"{name.strip()}\". The user's expense "
            f"categories are: {', '.join(names) or 'none'}. Use one of these exactly, or ask "
            "the user which one they mean."
        )
    return found[0]


def any_category(user, name):
    """The user's own active category called `name` (any case), of any kind."""
    choices = Category.objects.for_user(user).filter(archived=False)
    found = [c for c in choices if c.name.casefold() == name.strip().casefold()]
    if not found:
        names = sorted(c.name for c in choices)[:MAX_CATEGORY_NAMES]
        raise ProposalError(
            f"There's no category called \"{name.strip()}\". The user's categories are: "
            f"{', '.join(names) or 'none'}. Use one of these exactly, or ask the user which "
            "one they mean."
        )
    return found[0]


def errors_text(error):
    """A model ValidationError as one line naming each field."""
    if hasattr(error, "message_dict"):
        parts = []
        for name, messages in error.message_dict.items():
            prefix = "" if name == "__all__" else f"{name}: "
            parts.append(prefix + " ".join(messages))
        return " ".join(parts)
    return " ".join(error.messages)


def cad(amount):
    """$1,234.50, or -$1,234.50 (Decimal, never through float)."""
    amount = amount.quantize(Decimal("0.01"))
    return f"-${-amount:,}" if amount < 0 else f"${amount:,}"


def money_in(amount, currency):
    """`cad`, with the currency after it when it isn't Canadian dollars, as the pages write it."""
    return cad(amount) if currency == Currency.CAD else f"{cad(amount)} {currency}"


def signed(amount):
    """+$1,234.50 or -$1,234.50; $0.00 for no change."""
    return f"+{cad(amount)}" if amount > 0 else cad(amount)


def day_text(value):
    return dates.full(value)


def on_year(day, year):
    """`day` in `year` (Feb 29 becomes Feb 28)."""
    try:
        return day.replace(year=year)
    except ValueError:
        return day.replace(year=year, day=28)


def _months_from(start, count):
    span = Span.containing(Period.MONTHLY, start)
    for _ in range(count):
        yield span
        span = span.next()


def schedule(item):
    """Preview rows for a dated amount: when it's paid and what that comes to, month by
    month for up to PREVIEW_MONTHS from its start."""
    end = item.start_date if item.frequency == Frequency.ONCE else item.end_date
    months, payments, total = [], 0, Decimal("0.00")
    for span in _months_from(item.start_date, PREVIEW_MONTHS):
        if end is not None and span.start > end:
            break
        days = item.payment_dates(span.start, span.end)
        if days:
            months.append([f"{span.start:%b %Y}", len(days), cad(item.amount * len(days))])
            payments += len(days)
            total += item.amount * len(days)
    rows = [
        ["Each payment", cad(item.amount)],
        ["Paid", item.get_frequency_display()],
        ["First payment", day_text(item.start_date)],
    ]
    if item.frequency != Frequency.ONCE:
        rows.append(["Until", day_text(item.end_date) if item.end_date else "No end date"])
    shown = list(_months_from(item.start_date, PREVIEW_MONTHS))
    plural = "s" * (payments != 1)
    if end is not None and end <= shown[-1].end:
        rows.append(["In total", f"{cad(total)} over {payments} payment{plural}"])
    else:
        rows.append(
            [f"First {PREVIEW_MONTHS} months", f"{cad(total)} over {payments} payment{plural}"]
        )
    return {"rows": rows, "months": months, "notes": []}


# Field kinds stored by id: the user's own rows each may name, and what's said when one has
# gone since the proposal was made.
OBJECT_FIELDS = {
    "category": (lambda user: Category.objects.for_user(user), "Its category no longer exists."),
    "account": (
        lambda user: Account.objects.for_user(user),
        "Its linked account no longer exists.",
    ),
    # A goal or a sinking fund (update_goal changes either).
    "goal": (
        lambda user: (
            SinkingFund.objects.for_user(user).filter(archived=False).select_related("account")
        ),
        "The goal or fund no longer exists or is archived.",
    ),
    "income": (
        lambda user: IncomePeriod.objects.for_user(user),
        "That income no longer exists.",
    ),
    "expense": (
        lambda user: RecurringExpense.objects.for_user(user).select_related("category"),
        "That expense no longer exists.",
    ),
    "term": (lambda user: Term.objects.for_user(user), "That term no longer exists."),
    "trip": (lambda user: Trip.objects.for_user(user), "That trip no longer exists."),
    "manual_account": (
        lambda user: Account.objects.for_user(user).filter(
            source=AccountSource.MANUAL, archived=False
        ),
        "That account no longer exists or is archived.",
    ),
    "named_category": (
        lambda user: Category.objects.for_user(user).filter(archived=False),
        "That category no longer exists or is archived.",
    ),
    "transaction": (
        lambda user: Transaction.objects.for_user(user),
        "That transaction no longer exists.",
    ),
    "label": (
        lambda user: MerchantLabel.objects.for_user(user),
        "That e-transfer label no longer exists.",
    ),
    "room": (
        lambda user: ContributionRoom.objects.for_user(user),
        "That contribution room entry no longer exists.",
    ),
    "tuition": (
        lambda user: TuitionYear.objects.for_user(user),
        "That year's tuition no longer exists.",
    ),
}

# Field kinds holding a list of rows, stored by their ids: every one must still exist.
OBJECT_LISTS = {
    "transactions": (
        lambda user: Transaction.objects.for_user(user).select_related("category"),
        "One of its transactions no longer exists.",
    ),
}


def _compared(value, kind):
    """A stored argument, however it's written or ordered."""
    if kind == "money" and value is not None:
        return Decimal(value)
    if isinstance(value, list):
        return frozenset(value)
    return value.casefold() if isinstance(value, str) else value


class Kind:
    """One propose tool. `parse` turns the model's arguments into model field values, `build`
    makes the (unsaved, or edited and unsaved) object they describe and `check` validates it,
    `summary` and `preview` say what confirming will do, `apply` does it through the app's
    services and `form` is the app's own form for Tweak.

    The tool's name starts with its verb (`VERBS`). `writes` lists the models `apply` may
    write: confirming refuses anything else, and a guard test checks none is on the list the AI
    may never reach (`kinds.NEVER_AVAILABLE`)."""

    name = ""
    label = ""
    description = ""
    properties = {}
    required = ()
    # Field name -> "money" | "date" | "text" | "int" | "bool", a key of OBJECT_FIELDS
    # (stored by its id) or of OBJECT_LISTS (stored by their ids).
    fields = {}
    writes = ()
    # How its card is laid out (`proposals.present`). `key_rows`: labels of the preview rows it
    # shows; the rest, with the months and notes, fold under "Details". None: the whole preview is
    # what's being confirmed (the rows a delete takes), so only `said_rows`, which repeat the
    # summary, are left out. `leads_with_plan`: the number that matters is what it does to the plan.
    key_rows = None
    said_rows = ()
    leads_with_plan = False
    # The fields that say what a proposal is about (a budget's category): one the chat proposes
    # later about the same thing takes its place (`proposals.replace_earlier`). Empty: never.
    about = ()
    # For a change to something saved, the fields it can change: one proposed later corrects it only
    # when both change the same field. A new amount, then a new category, are two changes.
    changes = ()
    # The field with the date it counts from: $900 from January, then $950 from July, are two
    # changes too. The same amount from another date is the date corrected.
    starts = ""
    # Only one proposed the same day is corrected: another day's coffee is another purchase.
    corrected_same_day = False

    def likeness(self, args, earlier):
        """How surely a proposal with these stored `args` corrects one with the `earlier` ones:
        0 when it's another change. Of several alike, the likeliest is the one it replaces."""

        def same(names):
            return all(
                _compared(args.get(n), self.fields[n]) == _compared(earlier.get(n), self.fields[n])
                for n in names
            )

        def given(name):
            return args.get(name) is not None and earlier.get(name) is not None

        if not self.about or not same(self.about):
            return 0
        if self.changes and not any(given(name) for name in self.changes):
            return 0
        if not self.starts or same([self.starts]):
            return 2
        # Another date is a correction when only the date changed, or when none was said.
        return int(args.get(self.starts) is None or same(self.changes))

    @property
    def verb(self):
        return self.name.split("_", 1)[0]

    def tool(self):
        return {
            "name": self.name,
            "description": self.description,
            "parameters": {
                "type": "object",
                "properties": self.properties,
                "required": list(self.required),
                "additionalProperties": False,
            },
        }

    def parse(self, user, arguments):
        raise NotImplementedError

    def build(self, user, values):
        raise NotImplementedError

    def summary(self, obj):
        raise NotImplementedError

    def preview(self, obj):
        raise NotImplementedError

    def preview_on(self, obj, today=None):
        """The preview as of `today` (a chat turn's day; None is today). Kinds whose preview
        reads recent history (a budget's savings) override it; the rest ignore the day."""
        return self.preview(obj)

    def model_summary(self, obj):
        """The summary as the model is told it (without anything it mustn't see)."""
        return self.summary(obj)

    def apply(self, actor, user, values):
        raise NotImplementedError

    def form(self, user, obj, data=None):
        raise NotImplementedError

    def check(self, user, values):
        """The object these values describe, validated, or ProposalError."""
        obj = self.build(user, values)
        try:
            obj.full_clean()
        except ValidationError as error:
            raise ProposalError(errors_text(error)) from None
        return obj

    # Checks made only on a chat turn's draft (`proposals.draft`).

    def check_values(self, values, today):
        """Before validating, on a chat turn: refuse values that are almost surely a mistake (a
        date already over before `today`). Raises ProposalError."""

    def check_draft(self, obj, earlier, today):
        """After validating: refuse a draft that clashes with the turn's `earlier` drafts (the
        same budget twice) or, on a chat turn (`today` given), is almost surely a mistake.
        Raises ProposalError."""

    # Values as stored JSON and back.

    def dump(self, values):
        out = {}
        for name, value in values.items():
            kind = self.fields[name]
            if value is None:
                out[name] = None
            elif kind == "money":
                out[name] = str(value)
            elif kind == "date":
                out[name] = value.isoformat()
            elif kind in OBJECT_FIELDS:
                out[name] = str(value.pk)
            elif kind in OBJECT_LISTS:
                out[name] = [str(row.pk) for row in value]
            else:
                out[name] = value
        return out

    def load(self, user, data):
        values = {}
        for name, value in data.items():
            kind = self.fields[name]
            if value is None:
                values[name] = None
            elif kind == "money":
                values[name] = Decimal(value)
            elif kind == "date":
                values[name] = date.fromisoformat(value)
            elif kind in OBJECT_FIELDS:
                rows, missing = OBJECT_FIELDS[kind]
                found = rows(user).filter(pk=value).first()
                if found is None:
                    raise ProposalError(missing)
                values[name] = found
            elif kind in OBJECT_LISTS:
                rows, missing = OBJECT_LISTS[kind]
                by_pk = {str(row.pk): row for row in rows(user).filter(pk__in=value)}
                if len(by_pk) != len(set(value)):
                    raise ProposalError(missing)
                values[name] = [by_pk[pk] for pk in value]
            else:
                values[name] = value
        return values
