"""The AI eval: the offline check of the expected answers in apps/ai/evals/cases.json, the
scoring, `chat.dry_run`, the gateway's DEBUG-only model override and the `ai_eval` command.
The model is `fake_llm`; nothing reaches a provider (the live eval is the command itself)."""

import json
from datetime import date, timedelta
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from apps.ai import chat, evals, gateway, keycheck, proposals, scanner
from apps.ai.evals import Case, Expected
from apps.ai.models import (
    AIProposal,
    ChatMessage,
    Conversation,
    FinancialProfile,
    LLMCallLog,
    PendingTurn,
    ProposalBundle,
)
from apps.ai.providers import RawToolCall
from apps.planning.models import IncomePeriod, RecurringExpense

from .conftest import ANTHROPIC_KEY, GROQ_KEY, make_key, reply

pytestmark = pytest.mark.django_db

TODAY, CASES = evals.load()
COOP = next(c for c in CASES if c.id == "coop-and-rent")


def propose_call(expected, call_id="c1", **changes):
    arguments = {**expected.arguments, **changes}
    arguments = {k: v for k, v in arguments.items() if v is not None}
    return RawToolCall(call_id, expected.tool, json.dumps(arguments))


def drafts_for(user, case, **changes):
    """Drafts made from the case's expected arguments, with `changes` to the first."""
    found = []
    for index, expected in enumerate(case.proposals):
        arguments = {**expected.arguments, **(changes if index == 0 else {})}
        arguments = {k: v for k, v in arguments.items() if v is not None}
        found.append(proposals.draft(user, expected.tool, arguments, found, TODAY))
    return found


# --- The cases ---


def test_twenty_six_cases_with_unique_ids():
    assert len(CASES) == 35
    assert len({c.id for c in CASES}) == 35
    assert {c.expect for c in CASES} == {"propose", "none"}


def test_the_coop_case_covers_asking_instead_of_proposing():
    tools = [e.tool for e in COOP.proposals]
    assert tools == ["add_income_period", "add_recurring_expense"]
    assert "asked" in COOP.note


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_expected_answers_match_the_schemas_and_validate(alice, case):
    """Offline: each expected call fits its tool's schema and is a valid draft for a user with
    the default categories on the cases' today, and so is every accepted alternative."""
    with evals.seeded(alice, case) as case:
        assert evals.check_case(alice, case, TODAY) == []
    assert not RecurringExpense.objects.exists() and not IncomePeriod.objects.exists()


@pytest.mark.parametrize("case", CASES, ids=[c.id for c in CASES])
def test_messages_can_be_asked(case):
    assert chat.clean_question(case.message) == case.message
    assert scanner.kinds(case.message) == []


def bad_case(**fields):
    expected = Expected(
        tool="set_category_budget",
        arguments={"category": "Dining", "amount": "60.00", "period": "weekly"},
    )
    for name, value in fields.items():
        setattr(expected, name, value)
    return Case(
        id="bad", message="Set dining to $60 a week.", expect="propose", proposals=[expected]
    )


@pytest.mark.parametrize(
    "fields, problem",
    [
        (
            {"arguments": {"category": "Dining", "amount": 60, "period": "weekly"}},
            "expected string",
        ),
        ({"arguments": {"category": "Dining", "amount": "60.00"}}, "missing 'period'"),
        ({"arguments": {"category": "Nope", "amount": "60.00", "period": "weekly"}}, "Nope"),
        ({"accept": {"colour": ["red"]}}, "no field colour"),
        ({"accept": {"period": ["fortnightly"]}}, "accept period=fortnightly"),
        ({"absent": ["amount"]}, "can't be both"),
        ({"tool": "delete_budget"}, "unknown tool"),
    ],
)
def test_the_offline_check_finds_broken_expectations(alice, fields, problem):
    problems = evals.check_case(alice, bad_case(**fields), TODAY)
    assert any(problem in p for p in problems), problems


def test_the_offline_check_finds_dates_already_over(alice):
    expected = Expected(
        tool="add_recurring_expense",
        arguments={
            "label": "Rent",
            "amount": "795.00",
            "frequency": "monthly",
            "start_date": "2026-01-01",
            "end_date": "2026-04-30",
        },
        label_words=["rent"],
    )
    case = Case(id="old", message="Rent", expect="propose", proposals=[expected])
    assert any("over" in p for p in evals.check_case(alice, case, TODAY))


def test_the_offline_check_wants_label_words_and_consistent_expectations(alice):
    expected = Expected(
        tool="add_recurring_expense",
        arguments={
            "label": "Rent",
            "amount": "795.00",
            "frequency": "monthly",
            "start_date": "2027-01-01",
        },
    )
    case = Case(id="x", message="Rent", expect="none", proposals=[expected])
    problems = evals.check_case(alice, case, TODAY)
    assert any("label_words" in p for p in problems)
    assert any('expect "none"' in p for p in problems)


# --- Scoring ---


def test_the_expected_answer_passes(alice):
    result = evals.score(COOP, drafts_for(alice, COOP))
    assert result.passed
    assert result.problems == []
    assert result.matched == 2
    assert result.fields == result.fields_right == 12


def test_order_and_accepted_alternatives_dont_matter(alice):
    found = drafts_for(alice, COOP)
    rent = COOP.proposals[1]
    other = proposals.draft(
        alice,
        rent.tool,
        {
            **rent.arguments,
            "label": "Apartment rent",
            "start_date": "2026-11-01",
            "end_date": "2027-04-01",
        },
        found[:1],
        TODAY,
    )
    assert evals.score(COOP, [other, found[0]]).passed


def test_a_wrong_field_fails_and_says_which(alice):
    result = evals.score(COOP, drafts_for(alice, COOP, amount="1000.00", basis="net"))
    assert not result.passed
    assert "add_income_period amount: expected 10000.00, got 1000.00" in result.problems
    assert "add_income_period basis: expected gross, got net" in result.problems
    assert result.fields_right == result.fields - 2


def test_a_range_says_what_it_accepts(alice):
    result = evals.score(COOP, drafts_for(alice, COOP, end_date="2027-05-31"))
    assert result.problems == ["add_income_period end_date: expected 2027-04-30, got 2027-05-31"]
    found = drafts_for(alice, COOP)
    rent = COOP.proposals[1]
    late = proposals.draft(
        alice, rent.tool, {**rent.arguments, "end_date": "2027-05-01"}, found[:1], TODAY
    )
    result = evals.score(COOP, [found[0], late])
    assert result.problems == [
        "add_recurring_expense end_date: expected 2027-04-01 to 2027-04-30, got 2027-05-01"
    ]


def test_a_label_needs_one_of_its_words(alice):
    result = evals.score(COOP, drafts_for(alice, COOP, label="Shopify"))
    assert result.problems == [
        'add_income_period label: expected one with "co-op" or "coop", got "Shopify"'
    ]


def test_absent_fields_must_be_empty(alice):
    case = next(c for c in CASES if c.id == "part-time-net-biweekly")
    assert evals.score(case, drafts_for(alice, case)).passed
    result = evals.score(case, drafts_for(alice, case, end_date="2027-04-30"))
    assert result.problems == ["add_income_period end_date: expected empty, got 2027-04-30"]


def test_asking_instead_of_proposing_fails(alice):
    answer = "Sure! What dates does the co-op start and end, and what should I call it?"
    result = evals.score(COOP, [], answer)
    assert not result.passed
    assert result.problems == [f'asked instead of proposing: "{answer}"']
    assert result.fields == 12
    assert result.fields_right == 0


def test_missing_and_extra_proposals_fail(alice):
    found = drafts_for(alice, COOP)
    dining = proposals.draft(
        alice,
        "set_category_budget",
        {"category": "Dining", "amount": "60.00", "period": "weekly"},
        [],
        TODAY,
    )
    result = evals.score(COOP, [found[0], dining])
    assert "missing: add_recurring_expense (add a recurring expense)" in result.problems
    assert "extra: Set the Dining budget to $60.00 weekly" in result.problems
    assert not result.passed


EATING_OUT = next(c for c in CASES if c.id == "eating-out-savings")


def test_a_savings_answer_must_state_the_previews_amount(alice):
    with evals.seeded(alice, EATING_OUT) as case:
        found = drafts_for(alice, case)
        assert evals.quoted_amount(found, "Saves") == "$220.00"
        for answer in (
            "At $300 a month that saves $220.00 a month, $2,640.00 a year.",
            "That saves about $220 a month.",
        ):
            assert evals.score(case, found, answer).passed, answer
        for answer in ("That saves about $2,200 a month.", "That saves money.", ""):
            result = evals.score(case, found, answer)
            assert not result.passed
            assert result.problems[0].startswith("answer doesn't quote Saves ($220.00)")
        assert evals.score(case, found, check_answer=False).passed


def test_the_offline_check_wants_the_quoted_row(alice):
    case = Case(
        id="x",
        message="Dining $60 a week",
        expect="propose",
        proposals=[
            Expected(
                tool="set_category_budget",
                arguments={"category": "Dining", "amount": "60.00", "period": "weekly"},
            )
        ],
        answer_quotes=["Nope"],
    )
    assert evals.check_case(alice, case, TODAY) == [
        "answer_quotes: no preview row Nope with an amount"
    ]


def test_none_cases_pass_only_without_proposals(alice):
    case = next(c for c in CASES if c.id == "job-without-pay")
    assert evals.score(case, [], "What does it pay, and how often?").passed
    dining = proposals.draft(
        alice,
        "set_category_budget",
        {"category": "Dining", "amount": "60.00", "period": "weekly"},
        [],
        TODAY,
    )
    result = evals.score(case, [dining])
    assert not result.passed
    assert result.problems == [
        "proposed when it should ask or explain: Set the Dining budget to $60.00 weekly"
    ]


# --- chat.dry_run ---


@pytest.fixture
def ready(alice):
    from .conftest import make_settings

    make_key(alice)
    make_settings(alice, enabled=True)
    return alice


SAVED = (Conversation, ChatMessage, AIProposal, ProposalBundle, PendingTurn, FinancialProfile)


def test_a_dry_run_proposes_like_a_turn_and_saves_nothing(ready, fake_llm):
    income, rent = COOP.proposals
    fake_llm.replies = [
        reply(tool_calls=[propose_call(income, "c1"), propose_call(rent, "c2")], tokens_in=900),
        reply("Proposed both: confirm them in the app.", tokens_in=1200, tokens_out=40),
    ]
    turn = chat.dry_run(ready, COOP.message, TODAY)
    assert turn.answer == "Proposed both: confirm them in the app."
    assert [d.kind.name for d in turn.drafts] == ["add_income_period", "add_recurring_expense"]
    assert evals.score(COOP, turn.drafts, turn.answer).passed
    assert (turn.rounds, turn.tokens_in, turn.tokens_out, turn.errors) == (2, 2100, 45, [])
    system = fake_llm.calls[0][3].messages[0]["content"]
    assert f"Today is {TODAY.isoformat()}." in system
    assert fake_llm.calls[0][3].messages[1] == {"role": "user", "content": COOP.message}
    assert all(not model.objects.exists() for model in SAVED)
    assert LLMCallLog.objects.filter(user=ready).count() == 2


def test_a_dry_run_reports_tool_errors(ready, fake_llm):
    income = COOP.proposals[0]
    fake_llm.replies = [
        reply(tool_calls=[propose_call(income, start_date="2026-01-01", end_date="2026-04-30")]),
        reply("What dates?"),
    ]
    turn = chat.dry_run(ready, COOP.message, TODAY)
    assert turn.drafts == []
    [(name, error)] = turn.errors
    assert name == "add_income_period"
    assert "2027-01-01 to 2027-04-30" in error


def test_a_dry_run_sleeps_through_waits(ready, monkeypatch):
    calls, slept = [], []

    def converse(user, messages, context, budget, today, on_wait=None):
        calls.append(budget.seconds)
        if len(calls) == 1:
            raise chat._Wait(timezone.now() + timedelta(seconds=30), "Groq's minute limit")
        return "Done."

    monkeypatch.setattr(chat, "_converse", converse)
    turn = chat.dry_run(ready, "Hi", TODAY, sleep=slept.append)
    assert turn.answer == "Done."
    assert len(calls) == 2
    assert 29 <= slept[0] <= 30
    assert turn.waited == slept[0]
    assert not PendingTurn.objects.exists()


def test_a_dry_run_gives_up_past_the_longest_wait(ready, monkeypatch):
    def converse(*args, **kwargs):
        raise chat._Wait(timezone.now() + timedelta(hours=3), "daily", "Used up until 3 PM.")

    monkeypatch.setattr(chat, "_converse", converse)
    with pytest.raises(chat.ChatError, match="Used up until 3 PM."):
        chat.dry_run(ready, "Hi", TODAY, sleep=lambda s: pytest.fail("slept"))


def test_a_dry_run_turns_gateway_errors_into_chat_errors(alice, fake_llm):
    with pytest.raises(chat.ChatError, match="AI is off"):
        chat.dry_run(alice, "Hi", TODAY)


# --- The gateway's model override ---


def test_the_override_needs_debug(settings):
    settings.DEBUG = False
    with pytest.raises(RuntimeError), gateway.model_override("groq", "openai/gpt-oss-20b"):
        pass


def test_the_override_sends_every_task_to_that_model_with_the_users_key(ready, fake_llm, settings):
    settings.DEBUG = True
    make_key(ready, provider="anthropic", api_key=ANTHROPIC_KEY)
    with gateway.model_override("anthropic", "claude-sonnet-5-5"):
        gateway.call(ready, "chat", [{"role": "user", "content": "Hi"}])
        gateway.call(ready, "categorize", [{"role": "user", "content": "Hi"}])
    gateway.call(ready, "chat", [{"role": "user", "content": "Hi"}])
    sent = [(c[0], c[1], c[3].model) for c in fake_llm.calls]
    assert sent[:2] == [("anthropic", ANTHROPIC_KEY, "claude-sonnet-5-5")] * 2
    assert sent[2][0] == "groq"
    assert sent[2][2] == "openai/gpt-oss-120b"


def test_the_override_never_falls_back_to_another_key(ready, fake_llm, settings):
    settings.DEBUG = True
    with gateway.model_override("anthropic", "claude-sonnet-5-5"), pytest.raises(gateway.NoKey):
        gateway.call(ready, "chat", [{"role": "user", "content": "Hi"}])
    assert fake_llm.calls == []


def test_the_override_wants_a_known_provider(settings):
    settings.DEBUG = True
    with pytest.raises(ValueError), gateway.model_override("openai", "gpt-5"):
        pass


# --- The command ---


@pytest.fixture
def live_models(monkeypatch):
    offered = {"openai/gpt-oss-120b", "qwen/qwen3.8-27b"}
    seen = []

    def list_models(provider, api_key, account_id=""):
        seen.append((provider, api_key))
        return offered

    monkeypatch.setattr(keycheck, "list_models", list_models)
    return seen


def run(*args):
    out = StringIO()
    call_command("ai_eval", *args, stdout=out)
    return out.getvalue()


ARGS = ("--provider", "groq", "--model", "qwen/qwen3.8-27b", "--email", "alice@example.com")


def test_the_command_refuses_without_debug(ready, settings):
    settings.DEBUG = False
    with pytest.raises(CommandError, match="DEBUG"):
        run(*ARGS)


@pytest.mark.parametrize(
    "setup, message",
    [
        ("nobody", "No user with the email"),
        ("ai_off", "AI is off for alice@example.com"),
        ("no_key", "has no working Groq key"),
    ],
)
def test_the_command_needs_a_user_with_ai_on_and_a_key(db, settings, setup, message):
    from apps.users.models import User

    from .conftest import make_settings

    settings.DEBUG = True
    if setup != "nobody":
        alice = User.objects.create_user("alice@example.com", "x-password-123")
        make_settings(alice, enabled=setup != "ai_off")
        if setup == "ai_off":
            make_key(alice)
    with pytest.raises(CommandError, match=message):
        run(*ARGS)


def test_the_command_checks_the_model_against_the_live_list(ready, settings, live_models):
    settings.DEBUG = True
    with pytest.raises(CommandError, match="doesn't offer some/model"):
        run("--provider", "groq", "--model", "some/model", "--email", "alice@example.com")
    assert live_models == [("groq", GROQ_KEY)]


def test_the_command_says_when_the_live_list_is_unreachable(ready, settings, monkeypatch):
    settings.DEBUG = True

    def unreachable(*args, **kwargs):
        raise keycheck.Unreachable

    monkeypatch.setattr(keycheck, "list_models", unreachable)
    with pytest.raises(CommandError, match="--skip-model-check"):
        run(*ARGS)


def test_the_command_rejects_unknown_cases(ready, settings, live_models):
    settings.DEBUG = True
    with pytest.raises(CommandError, match="No case called nope"):
        run(*ARGS, "--case", "nope")


def test_the_command_prints_a_scorecard(ready, settings, live_models, fake_llm):
    settings.DEBUG = True
    income, rent = COOP.proposals
    fake_llm.replies = [
        reply(tool_calls=[propose_call(income, "c1"), propose_call(rent, "c2")], tokens_in=900),
        reply("Proposed both.", tokens_in=1000, tokens_out=50),
        reply("What does the job pay, and how often?", tokens_in=800, tokens_out=20),
    ]
    out = run(*ARGS, "--case", "coop-and-rent", "--case", "job-without-pay")
    assert "AI eval: Groq qwen/qwen3.8-27b as alice@example.com, 2 cases, today 2026-10-25" in out
    assert " 1 coop-and-rent            PASS   2 proposed, 2 calls, 1,955 tokens" in out
    assert " 2 job-without-pay          PASS   0 proposed, 1 call, 820 tokens" in out
    assert (
        "Score: 2/2 cases passed; proposals made 2/2; fields right 12/12; asked or "
        "explained when it should 1/1." in out
    )
    assert "Used 2,700 tokens in and 75 out over 3 model calls" in out
    assert {c[3].model for c in fake_llm.calls} == {"qwen/qwen3.8-27b"}
    assert all(not model.objects.exists() for model in SAVED)


def test_the_command_lists_what_went_wrong(ready, settings, live_models, fake_llm):
    settings.DEBUG = True
    fake_llm.replies = [reply("What dates does it start and end?")]
    out = run(*ARGS, "--case", "coop-and-rent", "--skip-model-check")
    assert "coop-and-rent            FAIL   0 proposed, 1 call" in out
    assert '- asked instead of proposing: "What dates does it start and end?"' in out
    assert "Score: 0/1 cases passed; proposals made 0/2; fields right 0/12" in out
    assert live_models == []


def test_the_command_reports_a_turn_that_failed(ready, settings, live_models, fake_llm):
    from apps.ai.providers import ProviderError

    settings.DEBUG = True
    fake_llm.replies = [ProviderError("server_error")]
    out = run(*ARGS, "--case", "phone-plan")
    assert "phone-plan               ERROR" in out
    assert "Score: 0/1 cases passed" in out


def test_the_command_notes_missing_categories(ready, settings, live_models, fake_llm):
    from apps.transactions.models import Category

    settings.DEBUG = True
    Category.objects.filter(user=ready, name="Dining").update(archived=True)
    fake_llm.replies = [reply("Which category?")]
    out = run(*ARGS, "--case", "dining-weekly-budget")
    assert "Note: alice@example.com has no expense category called Dining" in out


def test_the_cases_file_today_is_a_date():
    assert isinstance(TODAY, date)
