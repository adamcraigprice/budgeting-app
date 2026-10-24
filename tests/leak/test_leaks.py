"""Leak tests: fake statements (CSV and PDF) and Plaid payloads salted with banking identifiers
and personal details go through import, merchant cleanup, Plaid sync, every prompt builder and
the gateway down to the bytes each provider SDK would send. Nothing the scanner flags, and none
of the names or the street address, may reach a prompt (CLAUDE.md: "Never send banking
identifiers or statement files to the LLM"; decisions.md, "AI data rules wording").

Adding a prompt builder: put it in `apps/ai/prompt_data.py` (listed in `__all__`) and add a
case to BUILDER_CASES. Adding a function that calls `ai.gateway.call`: add a case to
GATEWAY_CALLER_CASES that runs it against the planted data. The two coverage tests at the
bottom fail until you do."""

import ast
import inspect
import json
from pathlib import Path

import pytest

from apps.ai import gateway, prompt_data, scanner, suggestions
from apps.ai.models import CallStatus, LLMCallLog
from apps.ai.tests.conftest import (
    ANTHROPIC_KEY,
    CF_ACCOUNT,
    CF_TOKEN,
    GROQ_KEY,
    make_key,
    make_settings,
)
from apps.banking import services as banking
from apps.banking.models import Account
from apps.core.audit import Actor
from apps.core.timebudget import TimeBudget
from apps.imports import parsers
from apps.imports import services as imports
from apps.imports.models import ImportRow
from apps.plaid_sync import services as plaid_services
from apps.plaid_sync import sync
from apps.plaid_sync.models import PlaidItem
from apps.plaid_sync.tests.conftest import make_credentials
from apps.transactions.models import Transaction

from . import statements

ROOT = Path(__file__).resolve().parents[2]


def problems(payload):
    """What in the payload must never reach a prompt: scanner kinds and canaries found."""
    text = json.dumps(payload, ensure_ascii=False, default=str).casefold()
    found = scanner.kinds(payload)
    return found + [f"name/address: {canary}" for canary in statements.CANARIES if canary in text]


def assert_prompt_safe(payloads):
    flagged = [(payload, found) for payload in payloads for found in [problems(payload)] if found]
    assert not flagged, "Sensitive text would reach a prompt:\n" + "\n".join(
        f"{found}: {payload}" for payload, found in flagged
    )


def import_statements(user, confirm=True):
    """Every fake statement into its own account; confirmed unless `confirm` is False."""
    actor = Actor.for_user(user)
    batches = []
    for name, data, kind in statements.statement_inputs():
        account = banking.create_account(actor, user=user, name=name, type=kind)
        batch = imports.create_batch(actor, account, data)
        if confirm:
            imports.confirm_group(actor, batch.group)
        batches.append(batch)
    return batches


def sync_plaid(user, fake_plaid):
    fake_plaid.info = statements.PLAID_INFO
    fake_plaid.accounts = list(statements.PLAID_ACCOUNTS)
    fake_plaid.sync_pages = statements.plaid_pages()
    item = PlaidItem.objects.create(
        user=user,
        credentials=make_credentials(user),
        item_id="item-leak",
        access_token=statements.ACCESS_TOKEN,
        institution_name="",
    )
    plaid_services.refresh_accounts(Actor.for_user(user), item)
    result = sync.sync_item(Actor.system(), item, TimeBudget(60))
    assert (result.error, result.added) == ("", len(statements.PLAID_TRANSACTIONS))
    return item


@pytest.fixture
def planted(alice, fake_plaid):
    """Alice with every fake statement imported and confirmed, two more waiting for review,
    and a Plaid item synced from the fake payloads."""
    import_statements(alice)
    actor = Actor.for_user(alice)
    for name, data, kind in statements.statement_inputs():
        if name in ("bmo_bank.csv", "bmo_statement.pdf"):
            account = banking.create_account(actor, user=alice, name="Pending", type=kind)
            imports.create_batch(actor, account, data)
    sync_plaid(alice, fake_plaid)
    return alice


# --- Prompt builders: every public function in apps/ai/prompt_data.py ---


def transaction_payloads(user):
    rows = [
        *Transaction.objects.for_user(user).select_related("category"),
        *ImportRow.objects.filter(user=user).select_related("category", "batch__account"),
    ]
    return [prompt_data.transaction(row) for row in rows]


def account_payloads(user):
    return [prompt_data.account(account) for account in Account.objects.for_user(user)]


# Builder name -> a function returning every payload that builder makes from a user's data.
BUILDER_CASES = {
    "transaction": transaction_payloads,
    "account": account_payloads,
}


def every_row(user):
    return [
        *Transaction.objects.for_user(user).select_related("category"),
        *ImportRow.objects.filter(user=user).select_related("category", "batch__account"),
    ]


def ask_about_every_row(user, ask):
    """Runs one of the suggestion calls over every planted row, a batch at a time. The wire's
    canned answer doesn't fit the schema, which is fine: what was sent is what's checked."""
    context = suggestions._Context(user)
    rows = every_row(user)
    for start in range(0, len(rows), suggestions.BATCH_SIZE):
        try:
            ask(context, rows[start : start + suggestions.BATCH_SIZE], TimeBudget(60))
        except gateway.InvalidOutput:
            pass


# "module:function" of each function that calls ai.gateway.call -> a function that runs it for
# the planted user (with the provider wire mocked) so the harness can check what was sent.
GATEWAY_CALLER_CASES = {
    "apps.ai.suggestions:_categorize": lambda user: ask_about_every_row(
        user, suggestions._categorize
    ),
    "apps.ai.suggestions:_names": lambda user: ask_about_every_row(user, suggestions._names),
}


# --- The inputs are as dirty as real ones ---


def raw_input_texts():
    texts = [data.decode() for _, data, _ in statements.statement_inputs()[:-1]]
    for line in [*statements.PDF_PREAMBLE, *statements.PDF_ROWS]:
        texts += [text for _, text in line or []]
    return texts + statements.plaid_raw_texts()


def test_the_fake_inputs_carry_every_sensitive_pattern():
    texts = raw_input_texts()
    assert set(scanner.kinds(texts)) == statements.EXPECTED_KINDS
    joined = " ".join(texts).casefold()
    assert [canary for canary in statements.CANARIES if canary not in joined] == []


def test_the_parsers_hand_cleanup_the_sensitive_text():
    """Cleanup, not the parser, is what removes it: parsed descriptions still carry it."""
    descriptions = [
        row.description
        for _, data, kind in statements.statement_inputs()
        for row in parsers.parse(data, debt=kind == "credit_card").rows
    ]
    found = set(scanner.kinds(descriptions))
    assert {"card_number", "email", "phone", "postal_code", "long_digit_string"} <= found


# --- Import, cleanup and Plaid sync leave only prompt-safe fields ---


def test_rows_waiting_for_review_are_prompt_safe(alice):
    import_statements(alice, confirm=False)
    rows = ImportRow.objects.filter(user=alice).select_related("category", "batch__account")
    assert rows.count() == sum(
        len(parsers.parse(data, debt=kind == "credit_card").rows)
        for _, data, kind in statements.statement_inputs()
    )
    assert_prompt_safe([prompt_data.transaction(row) for row in rows])


def test_confirmed_imports_are_prompt_safe(alice):
    import_statements(alice)
    assert ImportRow.objects.filter(user=alice).count() == 0
    assert Transaction.objects.for_user(alice).count() > 40
    assert_prompt_safe(transaction_payloads(alice))
    assert_prompt_safe(account_payloads(alice))


def test_plaid_sync_is_prompt_safe(alice, fake_plaid):
    sync_plaid(alice, fake_plaid)
    payloads = transaction_payloads(alice)
    assert len(payloads) == len(statements.PLAID_TRANSACTIONS)
    assert_prompt_safe(payloads)
    accounts = account_payloads(alice)
    assert {a["balance"] for a in accounts} == {"2410.55", "812.40"}
    assert_prompt_safe(accounts)


@pytest.mark.parametrize("name", sorted(BUILDER_CASES))
def test_each_prompt_builder_is_prompt_safe(planted, name):
    payloads = BUILDER_CASES[name](planted)
    assert payloads, f"The {name} case built nothing to check."
    assert_prompt_safe(payloads)


# --- What the gateway builds and the SDKs send ---

PROVIDER_KEYS = {
    "groq": (GROQ_KEY, ""),
    "cloudflare": (CF_TOKEN, CF_ACCOUNT),
    "anthropic": (ANTHROPIC_KEY, ""),
}
TOOL = {
    "name": "suggest_categories",
    "description": "Suggest a category for each transaction.",
    "parameters": {
        "type": "object",
        "properties": {
            "suggestions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"merchant": {"type": "string"}, "category": {"type": "string"}},
                    "required": ["merchant", "category"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["suggestions"],
        "additionalProperties": False,
    },
}


def use_provider(user, provider):
    api_key, account_id = PROVIDER_KEYS[provider]
    make_key(user, provider, api_key=api_key, account_id=account_id)
    make_settings(user, enabled=True, provider=provider)
    return api_key, account_id


def every_prompt(user):
    """A prompt built from everything the builders make: the most a builder could send."""
    data = {name: case(user) for name, case in BUILDER_CASES.items()}
    return [
        {"role": "system", "content": "You categorize a user's transactions. Answer in JSON."},
        {"role": "user", "content": json.dumps(data)},
    ]


@pytest.mark.parametrize("provider", sorted(PROVIDER_KEYS))
def test_what_reaches_each_provider_is_prompt_safe(planted, wire, provider):
    api_key, account_id = use_provider(planted, provider)
    result = gateway.call(planted, "categorize", every_prompt(planted), tools=[TOOL])
    assert result.text == wire.text
    assert len(wire.requests) == 1
    body = wire.requests[0].content.decode()
    assert_prompt_safe(wire.bodies)
    # The key travels in a header only; the Cloudflare account ID only in the URL.
    assert api_key not in body and api_key not in str(wire.requests[0].url)
    if account_id:
        assert account_id not in body
    log = LLMCallLog.objects.get(pk=result.log_id)
    assert log.status == CallStatus.OK
    assert_prompt_safe([log.payload, log.response])


def test_an_echoed_identifier_is_redacted_in_the_call_log(planted, wire):
    use_provider(planted, "groq")
    wire.text = "Card 4111 1111 1111 1111 belongs to jordan.quinlan@example.com"
    result = gateway.call(planted, "chat", every_prompt(planted))
    log = LLMCallLog.objects.get(pk=result.log_id)
    assert scanner.kinds(log.response) == []
    assert "[REDACTED:card_number]" in log.response and "[REDACTED:email]" in log.response


def test_a_builder_that_sent_raw_text_would_be_blocked(planted, wire):
    """The scanner is the second line: raw statement text never leaves, whatever a builder
    does, and the block is logged with pattern types only."""
    use_provider(planted, "groq")
    raw = [{"role": "user", "content": "\n".join(raw_input_texts())}]
    with pytest.raises(gateway.Blocked) as blocked:
        gateway.call(planted, "chat", raw)
    assert set(blocked.value.kinds) == statements.EXPECTED_KINDS
    assert wire.requests == []
    log = LLMCallLog.objects.get(user=planted)
    assert (log.status, log.payload, log.response) == (CallStatus.BLOCKED, "", "")


def test_every_gateway_caller_case_sends_only_prompt_safe_text(planted, wire):
    use_provider(planted, "groq")
    for name, case in GATEWAY_CALLER_CASES.items():
        before = len(wire.requests)
        case(planted)
        assert len(wire.requests) > before, f"{name} sent nothing to check."
        assert_prompt_safe(wire.bodies[before:])
    assert not LLMCallLog.objects.filter(user=planted, status=CallStatus.BLOCKED).exists()


def test_a_processor_handle_never_reaches_the_wire(planted, wire):
    """ "PAYPAL *JQUINLAN" and the other person-to-person processor rows reach the AI as the
    processor's name only, and aren't offered for a tidier name (your decision, decisions.md:
    "Processor handles never reach the AI")."""
    use_provider(planted, "groq")
    for case in GATEWAY_CALLER_CASES.values():
        case(planted)
    prompts = [json.loads(body["messages"][-1]["content"]) for body in wire.bodies]
    sent = json.dumps(prompts).casefold()
    for handle in ("jquinlan", "priyaraman", "okafor", "jordan quinlan"):
        assert handle not in sent
    merchants = {row["merchant"] for prompt in prompts for row in prompt.get("transactions", [])}
    assert {"PayPal", "Venmo", "Cash App", "Wise"} <= merchants
    named = {row["merchant"] for prompt in prompts for row in prompt.get("merchants", [])}
    assert not named & {"PayPal", "Venmo", "Cash App", "Wise"}
    assert "Pizza Nova" in merchants and "Pizza Nova" in named


# --- Coverage: a new prompt builder or gateway caller without a leak case fails here ---


def test_every_prompt_builder_has_a_leak_case():
    defined = {
        name
        for name, value in vars(prompt_data).items()
        if inspect.isfunction(value)
        and value.__module__ == prompt_data.__name__
        and not name.startswith("_")
    }
    assert set(prompt_data.__all__) == defined, "List every public builder in __all__."
    assert set(BUILDER_CASES) == defined, "Add a BUILDER_CASES entry for each builder."


def gateway_callers(source, module):
    """ "module:function" for every call to `ai.gateway.call` in the source, however
    gateway or call was imported ("<module>" for a call outside any function)."""
    tree = ast.parse(source)
    modules, functions = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            names = {alias.name: alias.asname or alias.name for alias in node.names}
            if (node.module or "").endswith("ai.gateway") or (
                node.level and node.module == "gateway"
            ):
                functions |= {asname for name, asname in names.items() if name == "call"}
            if (node.module or "").endswith("ai") or (node.level and node.module is None):
                modules |= {asname for name, asname in names.items() if name == "gateway"}
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.endswith("ai.gateway"):
                    modules.add(alias.asname or alias.name)

    def is_gateway_call(func):
        if isinstance(func, ast.Name):
            return func.id in functions
        if isinstance(func, ast.Attribute) and func.attr == "call":
            return ast.unparse(func.value) in modules
        return False

    found = set()

    def visit(node, scope):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                visit(child, [*scope, child.name])
                continue
            if isinstance(child, ast.Call) and is_gateway_call(child.func):
                found.add(f"{module}:{'.'.join(scope) or '<module>'}")
            visit(child, scope)

    visit(tree, [])
    return found


def app_gateway_callers():
    callers = set()
    for path in sorted((ROOT / "apps").rglob("*.py")):
        relative = path.relative_to(ROOT)
        if "tests" in relative.parts or relative == Path("apps/ai/gateway.py"):
            continue
        module = ".".join(relative.with_suffix("").parts)
        callers |= gateway_callers(path.read_text(), module)
    return callers


def test_every_gateway_caller_has_a_leak_case():
    assert app_gateway_callers() == set(GATEWAY_CALLER_CASES), (
        "Each function that calls ai.gateway.call needs a GATEWAY_CALLER_CASES entry."
    )


@pytest.mark.parametrize(
    "source",
    [
        "from apps.ai import gateway\ndef suggest(u):\n    gateway.call(u, 't', [])",
        "from apps.ai import gateway as gw\ndef suggest(u):\n    gw.call(u, 't', [])",
        "from . import gateway\ndef suggest(u):\n    gateway.call(u, 't', [])",
        "from .gateway import call\ndef suggest(u):\n    call(u, 't', [])",
        "from apps.ai.gateway import call as ask\ndef suggest(u):\n    return ask(u, 't', [])",
        "import apps.ai.gateway\ndef suggest(u):\n    apps.ai.gateway.call(u, 't', [])",
    ],
)
def test_the_caller_finder_sees_each_import_style(source):
    assert gateway_callers(source, "apps.x") == {"apps.x:suggest"}


def test_the_caller_finder_names_methods_and_ignores_other_calls():
    source = (
        "from apps.ai import gateway\n"
        "from apps.core import services\n"
        "class Chat:\n"
        "    def answer(self, u):\n"
        "        return gateway.call(u, 'chat', [])\n"
        "def other(u):\n"
        "    services.call(u)\n"
        "    gateway.tokens_this_month(u)\n"
    )
    assert gateway_callers(source, "apps.x") == {"apps.x:Chat.answer"}
