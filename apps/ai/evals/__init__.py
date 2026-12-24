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
budget, contribution room entry, trip or account balance, each with a `model` and its fields; a
field value of "@<name>" is a row made before it, or one of the user's categories); they're
added for the user just for that case (`seeded`) and deleted after. An expected `ref` (or
`parent_ref`) of "@<name>" means the ref of the row with that label, name or merchant (a
budget's: its category's name), and "@<name>" in `refs` means every such row. A proposal's `ref` is
scored by the row its draft names, `refs` by the transactions it names (in any order) and
`<field>_ref` by the row in that field.

A setup case (`topic`: an `ai.setup` topic key) is scripted: `turns` are the user's messages
in order, each the next turn of that topic's setup chat (the app's opener first, then each
message and the model's answer as `ask` would save them, through `chat.Script`). A turn with
`"expect": "none"` must propose nothing (it's missing what a good answer asks for); the case
is scored on every turn's drafts together. An ordinary case is one turn, its `message`.

A case's `rows` may also be a `label` (an e-transfer label: `raw_description` names the person,
as on their transfers) or `settings` (the user's settings, `term_mode` and the like: changed
for the case and put back after). "@det:<merchant>" in an expected `ref` is the detected
recurring charge of that merchant's seeded transactions (get_subscriptions' ref).

An `expect: "answer"` case is a question, not a change: it passes when nothing is proposed and
the answer states each figure in `reads`. A read names a read tool, one right call's `arguments`
and the paths (`quotes`: "asked_for.total_cad") of the amounts that answer it; they're worked out
by running that tool for the user (`expected_quotes`), so they hold whatever else is saved.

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

from apps.banking.models import Account, BalanceSnapshot
from apps.budgets.models import Budget, SinkingFund
from apps.planning.models import ContributionRoom, IncomePeriod, RecurringExpense, Term, Trip
from apps.transactions import labels
from apps.transactions.models import Category, MerchantLabel, Transaction
from apps.users.models import UserSettings

from .. import proposals, refs, setup

# The models a case's `rows` may add, by name.
ROW_MODELS = {
    "income": IncomePeriod,
    "expense": RecurringExpense,
    "account": Account,
    "balance": BalanceSnapshot,
    "category": Category,
    "transaction": Transaction,
    "fund": SinkingFund,
    "budget": Budget,
    "room": ContributionRoom,
    "trip": Trip,
    "term": Term,
    "label": MerchantLabel,
}
# A `settings` row changes the user's own UserSettings for the case (put back after).
SETTINGS = "settings"
# "@det:<merchant>": the detected recurring charge of that merchant's transactions.
DETECTED = "det:"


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
EXPECTS = ("propose", "none", "answer")
# What one turn of a scripted case may be held to: "" anything, "none" no proposal.
TURN_EXPECTS = ("", "none")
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
class Step:
    """One user message of a scripted case, and what that turn may do ("none": propose
    nothing, it should ask)."""

    message: str
    expect: str = ""


@dataclass
class Case:
    id: str
    message: str
    expect: str
    proposals: list
    note: str = ""
    rows: list = field(default_factory=list)
    answer_quotes: list = field(default_factory=list)
    # A setup case: its `ai.setup` topic key and every turn (the first is `message`).
    topic: str = ""
    turns: list = field(default_factory=list)
    # A question's reads: [{"tool", "arguments", "quotes": [path, …]}].
    reads: list = field(default_factory=list)

    @property
    def steps(self):
        """The case's turns in order: its `turns`, or its one `message`."""
        return self.turns or [Step(self.message)]

    @property
    def setup_topic(self):
        return setup.BY_KEY.get(self.topic) if self.topic else None


def load(path=CASES_FILE):
    """(today, cases) from the cases file."""
    data = json.loads(Path(path).read_text())
    cases = []
    for c in data["cases"]:
        turns = [Step(**t) for t in c.get("turns", [])]
        cases.append(
            Case(
                id=c["id"],
                message=c.get("message") or (turns[0].message if turns else ""),
                expect=c["expect"],
                note=c.get("note", ""),
                proposals=[Expected(**p) for p in c["proposals"]],
                rows=c.get("rows", []),
                answer_quotes=c.get("answer_quotes", []),
                reads=c.get("reads", []),
                topic=c.get("topic", ""),
                turns=turns,
            )
        )
    return date.fromisoformat(data["today"]), cases


@contextmanager
def seeded(user, case):
    """The case with its `rows` added for `user` and "@<name>" refs in its expected
    arguments resolved; the rows are deleted afterwards (they're never audited: the eval's own
    scaffolding, like a test's)."""
    made, put_back = [], []
    try:
        for row in case.rows:
            fields = {}
            for key, value in row.items():
                if key == "model":
                    continue
                if isinstance(value, str) and value.startswith("@"):
                    value = _resolve_field(user, made, value)
                fields[key] = value
            if row["model"] == SETTINGS:
                _change_settings(user, fields, made, put_back)
                continue
            if row["model"] == "label":
                fields["counterparty_hash"] = labels.counterparty_hash(
                    fields.pop("raw_description")
                )
            made.append(ROW_MODELS[row["model"]].objects.create(user=user, **fields))
        by_name = {}
        for obj in made:
            try:
                by_name.setdefault(_name_of(obj), []).append(refs.ref(obj))
            except ValueError:  # a row with no ref (contribution room, a label, settings)
                pass
            if isinstance(obj, Transaction):
                found = by_name.setdefault(DETECTED + obj.merchant_name, [])
                found[:] = [refs.detected_ref(user, obj.merchant_key)]
        expected = [
            replace(item, arguments=_expected_refs(user, by_name, item.arguments))
            for item in case.proposals
        ]
        yield replace(case, proposals=expected)
    finally:
        for obj in reversed(made):
            type(obj).objects.filter(pk=obj.pk).delete()
        for saved, before in put_back:
            UserSettings.objects.filter(pk=saved.pk).update(**before)


def _change_settings(user, fields, made, put_back):
    """A `settings` row: the user's UserSettings with `fields`, made for the case (deleted
    after) or changed (its earlier values put back after)."""
    saved = UserSettings.objects.filter(user=user).first()
    if saved is None:
        made.append(UserSettings.objects.create(user=user, **fields))
        return
    put_back.append((saved, {name: getattr(saved, name) for name in fields}))
    UserSettings.objects.filter(pk=saved.pk).update(**fields)


# --- Comparing values ---


def _normal(kind, name, value):
    """A field's value made comparable: Decimal, date, casefolded category ("" when empty) or
    account name, or the value as is."""
    what = kind.fields.get(name)
    if isinstance(value, list):
        return sorted(str(item).lower() for item in value)
    if value in (None, ""):
        return None if what != "category" else ""
    if what == "money":
        return Decimal(str(value).removeprefix("$").replace(",", "")).quantize(Decimal("0.01"))
    if what == "date":
        return value if isinstance(value, date) else date.fromisoformat(value)
    if what in ("category", "manual_account"):  # an expected account is named as the user would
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
    text = str(label or "").casefold()  # a label row (delete_merchant_label) by its text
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
    # Per expected tool: [proposals expected, made, fields, fields right] (the scorecard's
    # "By tool" table).
    by_tool: dict = field(default_factory=dict)

    def _tally(self, tool, made, fields, right):
        counts = self.by_tool.setdefault(tool, [0, 0, 0, 0])
        for index, value in enumerate((1, made, fields, right)):
            counts[index] += value

    def _missed(self, expected):
        """An expected proposal that wasn't made: its fields count, none right."""
        total = len(expected.checked_fields()) + bool(expected.label_words)
        self.fields += total
        self._tally(expected.tool, 0, total, 0)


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
    """The ref of the row a draft names (an update's or an end's; a detected charge's
    "det-" ref), or None."""
    for name, value in found.values.items():
        if found.kind.fields.get(name) in NAMED_ROWS and value is not None:
            return refs.ref(value)
    if found.values.get("merchant_key") and found.obj is not None:
        return refs.detected_ref(found.obj.user, found.values["merchant_key"])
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
        # A goal's label is its name, a transaction's its merchant.
        label = values.get("label", values.get("name", values.get("merchant")))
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


def _states(answer, amount):
    normal = (answer or "").replace(",", "")
    return any(
        re.search(re.escape(form.replace(",", "")) + r"(?![\d.,]*\d)", normal)
        for form in _amount_forms(amount)
    )


def expected_quotes(user, case, today):
    """[(path, amount)] a question's answer must state: its `reads` run for `user`. Raises
    LookupError for a path that holds no amount."""
    from .. import chat

    found = []
    for read in case.reads:
        data, _label = chat.run_tool(user, read["tool"], read["arguments"], today)
        data = json.loads(chat.for_model(data))
        for path in read["quotes"]:
            value = data
            for name in path.split("."):
                value = value[int(name) if isinstance(value, list) else name]
            # A row's reference: the answer writes it for the row's name.
            amount = refs.STAND_IN.fullmatch(str(value)) or AMOUNT.search(str(value))
            if amount is None:
                raise LookupError(path)
            found.append((path, amount.group()))
    return found


def _answer_problems(case, drafts, answer):
    problems = []
    for row_name in case.answer_quotes:
        amount = quoted_amount(drafts, row_name)
        if amount is None:
            problems.append(f"no preview row {row_name} to quote")
            continue
        if not _states(answer, amount):
            problems.append(
                f'answer doesn\'t quote {row_name} ({amount}): "{_answer_preview(answer)}"'
            )
    return problems


def _turn_problems(case, turns):
    """A scripted case's turns held to "none" that proposed anyway. `turns`: each turn's
    drafts, in order."""
    problems = []
    for number, (step, drafts) in enumerate(zip(case.steps, turns, strict=False), 1):
        if step.expect == "none" and drafts:
            names = ", ".join(d.summary for d in drafts)
            problems.append(f"turn {number} proposed when it should ask: {names}")
    return problems


def score(case, drafts, answer="", check_answer=True, turns=None, quotes=()):
    """How a turn's drafts (and answer) compare with the case's expected proposals; with
    `check_answer`, the answer must also state the case's `answer_quotes`. A scripted case's
    `drafts` are every turn's, `answer` the last turn's, and `turns` each turn's drafts (for
    the turns that must ask). A question's answer must state its `quotes` (`expected_quotes`)."""
    drafts = list(drafts)
    result = Score(case=case, passed=False, proposed=len(drafts))
    turn_problems = _turn_problems(case, turns or [])
    if case.expect in ("none", "answer"):
        if drafts:
            names = ", ".join(d.summary for d in drafts)
            result.problems.append(f"proposed when it should ask or explain: {names}")
        result.problems += [
            f'answer doesn\'t state {path} ({amount}): "{_answer_preview(answer)}"'
            for path, amount in quotes
            if not _states(answer, amount)
        ]
        result.passed = not result.problems
        return result
    if not drafts:
        for expected in case.proposals:
            result._missed(expected)
        result.problems.append(f'asked instead of proposing: "{_answer_preview(answer)}"')
        return result
    pairs, extra = _best_pairing(case.proposals, drafts)
    for expected, found in pairs:
        if found is None:
            result._missed(expected)
            result.problems.append(f"missing: {expected.tool} ({expected.kind.label.lower()})")
            continue
        result.matched += 1
        total, right, problems = _compare(expected, found)
        result.fields += total
        result.fields_right += right
        result._tally(expected.tool, 1, total, right)
        result.problems += problems
    for found in extra:
        result.problems.append(f"extra: {found.summary}")
    result.problems += turn_problems
    if check_answer:
        result.problems += _answer_problems(case, drafts, answer)
    result.passed = not result.problems
    return result


def errored(case, message):
    """The Score of a case whose run failed (`message`): nothing it expects was made."""
    result = Score(case=case, passed=False, problems=[f"error: {message}"])
    for expected in case.proposals:
        result._missed(expected)
    return result


# --- Running a case ---


@dataclass
class Run:
    """A case run through `chat.dry_run`, every turn of it: the drafts made, each turn's
    drafts, the last answer, tool calls sent back as errors, numbers not from the app,
    tokens, model calls, seconds waited for the provider's limits and how many waits."""

    drafts: list = field(default_factory=list)
    turns: list = field(default_factory=list)
    answer: str = ""
    errors: list = field(default_factory=list)
    unverified: list = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    rounds: int = 0
    waited: float = 0.0
    waits: int = 0


def run(user, case, today, **options):
    """Runs every turn of `case` (already `seeded`) as `user`, saving nothing: an ordinary case
    as a new chat's first turn, a setup case as its topic's chat from the opener on (each
    answer becomes the next turn's history). `options` go to `chat.dry_run` (sleep,
    on_wait). Raises ChatError or ValidationError like it."""
    from .. import chat

    found = Run()
    script = chat.Script.setup(user, case.setup_topic) if case.setup_topic else None
    on_wait = options.pop("on_wait", None)

    def counted(seconds, reason):
        # Every wait: the gateway's within a request and dry_run's between requests.
        found.waits += 1
        found.waited += seconds
        if on_wait is not None:
            on_wait(seconds, reason)

    for step in case.steps:
        turn = chat.dry_run(user, step.message, today, script=script, on_wait=counted, **options)
        found.drafts += turn.drafts
        found.turns.append(turn.drafts)
        found.answer = turn.answer
        found.errors += turn.errors
        found.unverified += [n for n in turn.unverified if n not in found.unverified]
        found.tokens_in += turn.tokens_in
        found.tokens_out += turn.tokens_out
        found.rounds += turn.rounds
        if script is not None:
            script = script.answered(step.message, turn)
    return found


# --- Offline check of the expected answers ---


def _with(arguments, name, value):
    changed = {**arguments}
    if value in (None, ""):
        changed.pop(name, None)
    else:
        changed[name] = value.isoformat() if isinstance(value, date) else value
    return changed


def _script_problems(user, case):
    """What's wrong with a case's topic and turns."""
    problems = []
    if case.topic and case.setup_topic is None:
        problems.append(f"unknown setup topic {case.topic}")
    elif case.setup_topic is not None and not case.setup_topic.applies(user):
        problems.append(f"the {case.topic} topic doesn't apply to this user (add its rows)")
    if case.turns and not case.topic:
        problems.append("only a setup case (with a topic) has turns")
    if case.turns and case.message != case.turns[0].message:
        problems.append("a case with turns gives its messages there, not in message")
    for number, step in enumerate(case.steps, 1):
        if step.expect not in TURN_EXPECTS:
            problems.append(f"turn {number}: expect must be empty or none")
    if case.expect == "propose" and case.steps[-1].expect == "none":
        problems.append("the last turn can't be held to none in a case that proposes")
    return problems


def _read_problems(user, case, today):
    """What's wrong with a question's reads: each must be a read tool's valid call whose
    result holds the amounts it quotes."""
    from .. import chat
    from ..schema import SchemaError, validate

    for read in case.reads:
        tool = chat.ALL_TOOLS.get(read["tool"])
        if tool is None or read["tool"] in proposals.KINDS:
            return [f"unknown read tool {read['tool']}"]
        try:
            validate(tool["parameters"], read["arguments"])
        except SchemaError as error:
            return [f"{read['tool']}: {error}"]
    try:
        expected_quotes(user, case, today)
    except (LookupError, TypeError) as error:
        return [f"reads: no amount at {error}"]
    except chat.ToolInputError as error:
        return [f"reads: {error}"]
    return []


def check_case(user, case, today):
    """Problems with a case's expected answers, as lines (empty when it's sound): each expected
    call must match its tool's schema and be a valid draft for `user` on `today`, and so must
    each accepted alternative; the scoring rules must name real fields; a setup case's topic
    must apply and its turns be sound; and the expected arguments must score as a pass."""
    from ..schema import SchemaError, validate

    problems = []
    if case.expect not in EXPECTS:
        problems.append(f"expect must be one of {', '.join(EXPECTS)}")
    if case.expect in ("none", "answer") and case.proposals:
        problems.append(f'an expect "{case.expect}" case lists no proposals')
    if (case.expect == "answer") != bool(case.reads):
        problems.append('an expect "answer" case, and only one, lists its reads')
    problems += _read_problems(user, case, today)
    if case.expect == "propose" and not case.proposals:
        problems.append('an expect "propose" case lists its proposals')
    problems += _script_problems(user, case)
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
        named_by = [n for n in ("label", "name", "merchant") if n in properties]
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
