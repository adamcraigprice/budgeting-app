"""The AI eval: realistic chat messages telling the AI about a change (`cases.json`), each with
the proposals a good answer makes, and the scoring that compares what a model proposed with
them. `manage.py ai_eval --provider --model --email` (DEBUG only) runs every case as a new
chat's first turn through `chat.dry_run` (the app's own prompt, tools and checks, through the
gateway with that user's own key, saving nothing) and prints a scorecard. Comparing the
scorecards of two models is how one is picked over another.

The expected answers are checked offline (`check_case`, run by the normal test suite): each
expected call must match its tool's strict schema and pass the app's own validation as a draft
on `TODAY`, and every accepted alternative too.

How a case is scored: proposals are paired with the expected ones of the same tool (the pairing
that matches the most fields). Every field in `arguments` is compared on its parsed value (money
as Decimal, dates, category names ignoring case) except `label` (or a goal's `name`: any of
`label_words`, ignoring case) and the fields in `ignore`; `accept` widens a field to a list of
values or a {"from", "to"} range; `absent` fields must be empty. A case passes when every
expected proposal is made with every field right and nothing else is proposed. `expect: "none"`
cases pass when nothing is proposed (the right answer asks or explains).

A case about something already saved ("my rent goes up", "my Visa balance is...") lists the
`rows` it needs (an income, recurring expense, account, category, transaction, sinking fund,
budget, contribution room entry or trip, each with a `model` and its fields; a field value of
"@<name>" is a row made before it, or one of the user's categories); they're added for the user
just for that case (`seeded`) and deleted after. An expected `ref` (or `parent_ref`) of
"@<name>" means the ref of the row with that label, name or merchant (a budget's: its
category's name), and "@<name>" in `refs` means every such row. A proposal's `ref` is
scored by the row its draft names, `refs` by the transactions it names (in any order) and
`<field>_ref` by the row in that field.

A case's `answer_quotes` names preview rows ("Saves") whose first amount the answer must state,
as the app worked it out ("what does that save": the number comes from Python, never the
model). The offline check only checks that the expected drafts' previews have those rows."""

import itertools
import json
import re
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from apps.banking.models import Account
from apps.budgets.models import Budget, SinkingFund
from apps.planning.models import ContributionRoom, IncomePeriod, RecurringExpense, Trip
from apps.transactions.models import Category, Transaction

from .. import proposals, refs

# The models a case's `rows` may add, by name.
ROW_MODELS = {
    "income": IncomePeriod,
    "expense": RecurringExpense,
    "account": Account,
    "category": Category,
    "transaction": Transaction,
    "fund": SinkingFund,
    "budget": Budget,
    "room": ContributionRoom,
    "trip": Trip,
}


def _name_of(obj):
    """What "@<name>" calls a seeded row: its label, name or merchant (a budget: its
    category's name)."""
    if isinstance(obj, Budget):
        return obj.category.name
    for field_name in ("label", "name", "merchant_name"):
        value = getattr(obj, field_name, None)
        if value:
            return value
    return ""


def _resolve_field(user, made, value):
    """A row field's "@<name>": a row made earlier in the case, else the user's category."""
    name = value[1:]
    for obj in made:
        if _name_of(obj) == name:
            return obj
    return Category.objects.for_user(user).get(name__iexact=name)


def _expected_refs(user, by_name, arguments):
    """The arguments with "@<name>" refs made real (`ref`, `*_ref` and `refs`)."""
    out = {**arguments}
    for key, value in arguments.items():
        if key == "refs" and isinstance(value, list):
            found = []
            for item in value:
                found += by_name.get(item[1:], [item]) if item.startswith("@") else [item]
            out[key] = found
        elif (key == "ref" or key.endswith("_ref")) and str(value).startswith("@"):
            name = value[1:]
            if name in by_name:
                out[key] = by_name[name][0]
            else:
                category = Category.objects.for_user(user).filter(name__iexact=name).first()
                out[key] = refs.ref(category) if category else value
    return out


CASES_FILE = Path(__file__).with_name("cases.json")
EXPECTS = ("propose", "none")
ANSWER_PREVIEW = 160


@dataclass
class Expected:
    tool: str
    arguments: dict
    label_words: list = field(default_factory=list)
    accept: dict = field(default_factory=dict)
    ignore: list = field(default_factory=list)
    absent: list = field(default_factory=list)

    @property
    def kind(self):
        return proposals.KINDS[self.tool]

    def checked_fields(self):
        """The fields scored besides the label, in a stable order."""
        names = [n for n in self.arguments if n != "label" and n not in self.ignore]
        return names + [n for n in self.absent if n not in names]


@dataclass
class Case:
    id: str
    message: str
    expect: str
    proposals: list
    note: str = ""
    rows: list = field(default_factory=list)
    answer_quotes: list = field(default_factory=list)


def load(path=CASES_FILE):
    """(today, cases) from the cases file."""
    data = json.loads(Path(path).read_text())
    cases = [
        Case(
            id=c["id"],
            message=c["message"],
            expect=c["expect"],
            note=c.get("note", ""),
            proposals=[Expected(**p) for p in c["proposals"]],
            rows=c.get("rows", []),
            answer_quotes=c.get("answer_quotes", []),
        )
        for c in data["cases"]
    ]
    return date.fromisoformat(data["today"]), cases


@contextmanager
def seeded(user, case):
    """The case with its `rows` added for `user` and "@<name>" refs in its expected
    arguments resolved; the rows are deleted afterwards (they're never audited: the eval's own
    scaffolding, like a test's)."""
    made = []
    try:
        for row in case.rows:
            fields = {}
            for key, value in row.items():
                if key == "model":
                    continue
                if isinstance(value, str) and value.startswith("@"):
                    value = _resolve_field(user, made, value)
                fields[key] = value
            made.append(ROW_MODELS[row["model"]].objects.create(user=user, **fields))
        by_name = {}
        for obj in made:
            try:
                by_name.setdefault(_name_of(obj), []).append(refs.ref(obj))
            except ValueError:  # a row with no ref (contribution room)
                pass
        expected = [
            replace(item, arguments=_expected_refs(user, by_name, item.arguments))
            for item in case.proposals
        ]
        yield replace(case, proposals=expected)
    finally:
        for obj in reversed(made):
            type(obj).objects.filter(pk=obj.pk).delete()


# --- Comparing values ---


def _normal(kind, name, value):
    """A field's value made comparable: Decimal, date, casefolded category name ("" when
    empty), or the value as is."""
    what = kind.fields.get(name)
    if isinstance(value, list):
        return sorted(str(item).lower() for item in value)
    if value in (None, ""):
        return None if what != "category" else ""
    if what == "money":
        return Decimal(str(value).removeprefix("$").replace(",", "")).quantize(Decimal("0.01"))
    if what == "date":
        return value if isinstance(value, date) else date.fromisoformat(value)
    if what == "category":
        return (value.name if hasattr(value, "name") else str(value)).strip().casefold()
    return value


def _shown(value):
    if value in (None, ""):
        return "empty"
    if hasattr(value, "name"):
        return value.name
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _wanted(expected, name):
    """What the field may be, in words ("2027-04-30", "2027-04-01 to 2027-04-30")."""
    if name in expected.absent:
        return "empty"
    rule = expected.accept.get(name)
    if isinstance(rule, dict):
        return f"{rule['from']} to {rule['to']}"
    if isinstance(rule, list):
        return " or ".join(_shown(v) for v in rule)
    return _shown(expected.arguments[name])


def field_ok(expected, name, value):
    """Whether a proposal's (parsed) value for `name` is right."""
    kind = expected.kind
    got = _normal(kind, name, value)
    if name in expected.absent:
        return got in (None, "")
    rule = expected.accept.get(name)
    if isinstance(rule, dict):
        low, high = _normal(kind, name, rule["from"]), _normal(kind, name, rule["to"])
        return got not in (None, "") and low <= got <= high
    if isinstance(rule, list):
        return got in [_normal(kind, name, v) for v in rule]
    return got == _normal(kind, name, expected.arguments[name])


def label_ok(expected, label):
    if not expected.label_words:
        return True
    text = (label or "").casefold()
    return any(word.casefold() in text for word in expected.label_words)


# --- Scoring a case ---


@dataclass
class Score:
    """One case's result. `fields`/`fields_right` count scored fields (labels included) over
    the expected proposals; `problems` says what was wrong, one line each."""

    case: Case
    passed: bool
    proposed: int = 0
    matched: int = 0
    fields: int = 0
    fields_right: int = 0
    problems: list = field(default_factory=list)


# Field kinds holding the row a proposal changes (not one it merely mentions, a category).
NAMED_ROWS = (
    "income",
    "expense",
    "goal",
    "term",
    "trip",
    "manual_account",
    "named_category",
    "transaction",
    "row",  # delete_item's
)


def _named_ref(found):
    """The ref of the row a draft names (an update's or an end's), or None."""
    for name, value in found.values.items():
        if found.kind.fields.get(name) in NAMED_ROWS and value is not None:
            return refs.ref(value)
    return None


def _row_refs(found):
    """`refs` (the transactions a draft names) and `<field>_ref` for each other row it holds."""
    out = {}
    for name, value in found.values.items():
        if isinstance(value, list):
            out["refs"] = [refs.ref(row) for row in value]
        elif hasattr(value, "_meta"):
            try:
                out[f"{name}_ref"] = refs.ref(value)
            except ValueError:
                pass
    return out


def _compare(expected, found):
    """(fields checked, fields right, problems) for one expected proposal and one draft."""
    values = {**found.values, **_row_refs(found), "ref": _named_ref(found)}
    problems, right = [], 0
    names = expected.checked_fields()
    for name in names:
        if field_ok(expected, name, values.get(name)):
            right += 1
        else:
            problems.append(
                f"{expected.tool} {name}: expected {_wanted(expected, name)}, "
                f"got {_shown(values.get(name))}"
            )
    total = len(names)
    if expected.label_words:
        total += 1
        label = values.get("label", values.get("name"))  # a goal's label is its name
        if label_ok(expected, label):
            right += 1
        else:
            words = " or ".join(f'"{w}"' for w in expected.label_words)
            problems.append(f'{expected.tool} label: expected one with {words}, got "{label}"')
    return total, right, problems


def _best_pairing(expected, drafts):
    """[(expected, draft or None)] pairing each expected proposal with a draft of the same
    tool so the most fields are right, and the drafts left over."""
    pairs, left = [], list(drafts)
    for tool in dict.fromkeys(e.tool for e in expected):
        wanted = [e for e in expected if e.tool == tool]
        offered = [d for d in left if d.kind.name == tool]
        best, best_right = None, -1
        size = min(len(wanted), len(offered))
        for chosen in itertools.permutations(offered, size):
            right = sum(_compare(e, d)[1] for e, d in zip(wanted, chosen, strict=False))
            if right > best_right:
                best, best_right = chosen, right
        best = list(best or ())
        pairs += [(e, best[i] if i < len(best) else None) for i, e in enumerate(wanted)]
        left = [d for d in left if not any(d is b for b in best)]
    return pairs, left


def _answer_preview(answer):
    text = " ".join((answer or "").split())
    return text if len(text) <= ANSWER_PREVIEW else text[: ANSWER_PREVIEW - 1] + "…"


AMOUNT = re.compile(r"-?\$[\d,]+(?:\.\d\d)?")


def quoted_amount(drafts, row_name):
    """The first amount in the preview row `row_name` of any of `drafts` ("$220.00"), or None."""
    for found in drafts:
        for name, value in found.preview["rows"]:
            match = name == row_name and AMOUNT.search(str(value))
            if match:
                return match.group()
    return None


def _amount_forms(amount):
    """The ways an answer may write `amount`: "$2,640.00", "$2640.00", "$2,640", "$2640"."""
    plain = amount.replace(",", "")
    forms = {amount, plain}
    if plain.endswith(".00"):
        forms |= {amount[:-3], plain[:-3]}
    return forms


def _answer_problems(case, drafts, answer):
    problems = []
    text = answer or ""
    for row_name in case.answer_quotes:
        amount = quoted_amount(drafts, row_name)
        if amount is None:
            problems.append(f"no preview row {row_name} to quote")
            continue
        normal = text.replace(",", "")
        if not any(
            re.search(re.escape(form.replace(",", "")) + r"(?![\d.,]*\d)", normal)
            for form in _amount_forms(amount)
        ):
            problems.append(
                f'answer doesn\'t quote {row_name} ({amount}): "{_answer_preview(answer)}"'
            )
    return problems


def score(case, drafts, answer="", check_answer=True):
    """How a turn's drafts (and answer) compare with the case's expected proposals; with
    `check_answer`, the answer must also state the case's `answer_quotes`."""
    drafts = list(drafts)
    result = Score(case=case, passed=False, proposed=len(drafts))
    if case.expect == "none":
        result.passed = not drafts
        if drafts:
            names = ", ".join(d.summary for d in drafts)
            result.problems.append(f"proposed when it should ask or explain: {names}")
        return result
    if not drafts:
        result.fields = sum(len(e.checked_fields()) + bool(e.label_words) for e in case.proposals)
        result.problems.append(f'asked instead of proposing: "{_answer_preview(answer)}"')
        return result
    pairs, extra = _best_pairing(case.proposals, drafts)
    for expected, found in pairs:
        if found is None:
            result.fields += len(expected.checked_fields()) + bool(expected.label_words)
            result.problems.append(f"missing: {expected.tool} ({expected.kind.label.lower()})")
            continue
        result.matched += 1
        total, right, problems = _compare(expected, found)
        result.fields += total
        result.fields_right += right
        result.problems += problems
    for found in extra:
        result.problems.append(f"extra: {found.summary}")
    if check_answer:
        result.problems += _answer_problems(case, drafts, answer)
    result.passed = not result.problems
    return result


# --- Offline check of the expected answers ---


def _with(arguments, name, value):
    changed = {**arguments}
    if value in (None, ""):
        changed.pop(name, None)
    else:
        changed[name] = value.isoformat() if isinstance(value, date) else value
    return changed


def check_case(user, case, today):
    """Problems with a case's expected answers, as lines (empty when it's sound): each expected
    call must match its tool's schema and be a valid draft for `user` on `today`, and so must
    each accepted alternative; the scoring rules must name real fields; and the expected
    arguments must score as a pass."""
    from ..schema import SchemaError, validate

    problems = []
    if case.expect not in EXPECTS:
        problems.append(f"expect must be one of {', '.join(EXPECTS)}")
    if case.expect == "none" and case.proposals:
        problems.append('an expect "none" case lists no proposals')
    if case.expect == "propose" and not case.proposals:
        problems.append('an expect "propose" case lists its proposals')
    drafts = []
    for expected in case.proposals:
        if expected.tool not in proposals.KINDS:
            problems.append(f"unknown tool {expected.tool}")
            continue
        tool = expected.kind.tool()
        properties = tool["parameters"]["properties"]
        try:
            validate(tool["parameters"], expected.arguments)
        except SchemaError as error:
            problems.append(f"{expected.tool}: {error}")
            continue
        named = [*expected.accept, *expected.ignore, *expected.absent]
        for name in named:
            if name not in properties:
                problems.append(f"{expected.tool}: no field {name}")
        for name in expected.absent:
            if name in tool["parameters"]["required"] or name in expected.arguments:
                problems.append(f"{expected.tool}: {name} can't be both given and absent")
        for name in expected.accept:
            if name not in expected.arguments:
                problems.append(f"{expected.tool}: accept names {name}, not in arguments")
        named_by = [n for n in ("label", "name") if n in properties]
        wants_words = any(
            n in tool["parameters"]["required"] or n in expected.arguments for n in named_by
        )
        if wants_words and not expected.label_words:
            problems.append(f"{expected.tool}: label_words missing")
        try:
            found = proposals.draft(user, expected.tool, expected.arguments, drafts, today)
        except proposals.ProposalError as error:
            problems.append(f"{expected.tool}: {error.message}")
            continue
        drafts.append(found)
        for name, rule in expected.accept.items():
            if name not in properties:
                continue
            values = [rule["from"], rule["to"]] if isinstance(rule, dict) else rule
            for value in values:
                variant = _with(expected.arguments, name, value)
                try:
                    validate(tool["parameters"], variant)
                    proposals.draft(user, expected.tool, variant, drafts[:-1], today)
                except SchemaError as error:
                    problems.append(f"{expected.tool} accept {name}={value}: {error}")
                except proposals.ProposalError as error:
                    problems.append(f"{expected.tool} accept {name}={value}: {error.message}")
    for row_name in case.answer_quotes:
        if quoted_amount(drafts, row_name) is None:
            problems.append(f"answer_quotes: no preview row {row_name} with an amount")
    if not problems and case.expect == "propose":
        result = score(case, drafts, check_answer=False)
        problems += [f"the expected answer doesn't score as a pass: {p}" for p in result.problems]
    return problems
