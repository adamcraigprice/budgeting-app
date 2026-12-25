"""Toolsets and the prompt budget: every chat call sends the core reads plus toolsets picked
in Python (the question's words, the page the chat was opened from, toolsets used earlier),
within 6,500 estimated tokens with Groq's max_tokens; `use_tools` loads another. The model is
`fake_llm`; nothing reaches a provider."""

import functools
import itertools
import json
from datetime import date

import pytest
from django.urls import reverse

from apps.ai import chat, gateway, routing, scanner, toolsets
from apps.ai.evals import load as load_cases
from apps.ai.models import ChatMessage
from apps.ai.providers import RawToolCall
from apps.core import navigation
from apps.core.audit import Actor
from apps.core.timebudget import TimeBudget
from apps.users.services import set_term_mode

from .conftest import reply

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 24)


def offered(fake_llm, call=0):
    return [tool["name"] for tool in fake_llm.calls[call][3].tools]


def ask(user, text, conversation=None, page=None):
    return chat.ask(user, conversation, text, TimeBudget(200), TODAY, page=page)


# --- The groups ---


def test_every_tool_is_in_the_core_or_exactly_one_toolset():
    grouped = list(toolsets.CORE) + [n for t in toolsets.TOOLSETS.values() for n in t.tools]
    assert len(grouped) == len(set(grouped))
    assert set(grouped) == set(chat.ALL_TOOLS)
    assert {toolsets.of(name) for name in toolsets.CORE} == {None}
    assert toolsets.of("set_category_budget") == "budgets" and toolsets.of("use_tools") is None


def test_every_page_names_a_toolset():
    assert set(toolsets.PAGES.values()) <= set(toolsets.TOOLSETS)


def test_every_page_key_the_navigation_gives_is_a_known_page():
    # The assistant panel sends these keys; one missing here would be dropped silently.
    keys = {tab.page for section in navigation.NAV for tab in section.tabs if tab.page}
    keys |= {key for _, key in navigation.SETTINGS_PAGES}
    assert keys <= set(toolsets.PAGES)
    # Every tab outside the Assistant's own section has a key.
    for section in navigation.NAV:
        for tab in section.tabs:
            assert tab.page or section.label == "Assistant", tab.label


def test_every_page_has_a_section_with_two_or_three_starters():
    assert set(toolsets.SECTION_OF) == set(toolsets.PAGES)
    assert set(toolsets.SECTIONS) == set(toolsets.STARTERS)
    for section, starters in toolsets.STARTERS.items():
        assert 2 <= len(starters) <= 3, section
        for starter in starters:
            assert len(starter) <= chat.MAX_QUESTION
            assert not scanner.scan(starter), starter
    assert toolsets.starters_for("budgets") == toolsets.STARTERS["spending"]
    assert toolsets.starters_for("runway") == toolsets.STARTERS["plan"]
    assert toolsets.starters_for(None) == toolsets.starters_for("nope") == toolsets.STARTERS["home"]


def test_a_new_page_key_brings_its_toolset_first(alice):
    assert toolsets.candidates("How am I doing?", page="home") == ["budgets"]
    assert toolsets.candidates("Add a goal", page="net_worth")[0] == "accounts"


def test_use_tools_is_a_strict_tool_naming_every_toolset(alice):
    gateway._check_tools(chat.tools_for(alice))
    schema = chat.USE_TOOLS["parameters"]
    assert schema["properties"]["toolset"]["enum"] == list(toolsets.TOOLSETS)
    for key in toolsets.TOOLSETS:
        assert f"{key} (" in chat.USE_TOOLS["description"]


def test_words_pick_toolsets_earliest_mention_first():
    assert toolsets.from_words("How much did I spend on dining?") == []
    plan = ["plan", "plan_items"]
    assert toolsets.from_words("Cap groceries at $400; my rent goes up") == ["budgets", *plan]
    assert toolsets.from_words("my rent goes up, cap groceries") == [*plan, "budgets"]
    assert toolsets.from_words("I quit at the end of the month") == ["plan_items"]
    assert toolsets.from_words("Only spend $300 a month on eating out") == ["budgets"]
    assert toolsets.from_words("Add my detected Netflix charge")[:1] == ["subscriptions"]
    assert toolsets.from_words("My T2202 says $6,800") == ["registered"]
    assert toolsets.from_words("Turn on term mode") == ["terms"]
    assert toolsets.from_words("How long will my savings last?") == ["forecasts"]
    for question in (
        "Can I buy a $300 jacket?",
        "What can I safely spend this week?",
        "Do I have enough for concert tickets?",
        "Can I cover my bills until my next pay?",
        "How much do I have left to spend?",
    ):
        assert toolsets.from_words(question)[0] == "budgets", question
    assert toolsets.from_words("Can I afford a $1,800 apartment?") == ["budgets", "forecasts"]
    assert toolsets.from_words("How much TFSA room do I have?") == ["registered"]
    assert toolsets.from_words("What's my return on my RRSP?")[:1] == ["accounts"]
    assert toolsets.from_words("How did my TFSA do this year?")[:1] == ["accounts"]
    assert toolsets.from_words("Did my RRSP make or lose money?")[:1] == ["accounts"]
    assert toolsets.from_words("My tuition is $6,800") == ["plan", "plan_items", "registered"]
    assert toolsets.from_words("Save $10k for a car") == ["goals"]
    assert toolsets.from_words("When did I last buy from Amazon?")[:1] == ["transactions"]


@pytest.mark.parametrize(
    "said",
    [
        "i spent 14.50 on lunch",
        "i spent 14.50 on lunch with my credit card",
        "spent 20 at walmart",
        "bought groceries for 45 on my visa",
        "paid 12 for parking",
        "coffee 4 on my credit card",
        "lunch 14.50",
        "gas 40 yesterday",
        "add lunch 14.50",
        "can you add lunch 14.50?",
        "ok so I just spent 1,200 on a laptop",
        "got 50 from tutoring",
        "spent 8 bucks on coffee. how much is left for dining?",
        "I paid $14.50 cash for lunch",
    ],
)
def test_a_purchase_typed_fast_gets_the_tool_that_adds_it(said, alice):
    """Without a "$" the model had to ask for the tool first, one more request (ISSUE-803)."""
    assert toolsets.from_words(said)[0] == "entries"
    _, context = chat._first_messages(alice, None, said, TODAY, "{}")
    assert "entries" in context.toolsets


@pytest.mark.parametrize(
    "asked",
    [
        "how much did i spend on 3 trips",
        "how much have i spent on 2 weeks of groceries",
        "tell me how much i spent on 3 trips",
        "i spent 3 days in montreal",
        "did i spend more than 500 on food",
        "What did I buy for 20 dollars?",
        "what if i spent 100 less a month on dining",
        "would i be over if i spent 200 on a bike",
        "I got a raise to 22 an hour",
        "set my dining budget to 200",
        "dining budget 200",
        "budget 200 for dining",
        "rent is 900 on the 1st",
        "i have 2400 in chequing",
        "december 18 to 27",
        "add 200 to my car goal",
        "add rent 900 every month",
        "Save 500 for a bike",
    ],
)
def test_a_number_in_a_question_or_a_plan_doesnt_add_a_purchase(asked):
    assert "entries" not in toolsets.from_words(asked)


def test_everyday_words_for_cancelling_and_looking_up():
    for said in ("cancel netflix", "i cancelled spotify", "unsubscribe me from netflix"):
        assert "end_plan_item" in toolsets.tool_names(toolsets.from_words(said)), said
    assert "plan_items" not in toolsets.from_words("What if I cancelled the priciest one?")
    for asked in (
        "what did i buy on dec 18",
        "how much did i spend on my dog",
        "how much did i spend at walmart",
        "what have i bought this week",
    ):
        assert toolsets.from_words(asked)[0] == "transactions", asked
    assert toolsets.from_words("how much did i spend on groceries") == []


def test_candidates_put_requested_then_page_then_words_then_earlier():
    found = toolsets.candidates(
        "set a budget", page="goals", earlier=["plan", "budgets"], requested=["accounts"]
    )
    assert found == ["accounts", "goals", "budgets", "plan"]
    assert toolsets.candidates("hi", page="nowhere", earlier=["bogus"]) == []


@pytest.mark.parametrize("case", load_cases()[1], ids=lambda case: case.id)
def test_each_eval_question_picks_the_toolsets_its_tools_need(case, alice):
    """The eval's questions alone (no page, no earlier chat) get the tools they should call; a
    setup case's every turn, in its topic."""
    tools = [p.tool for p in case.proposals] + [read["tool"] for read in case.reads]
    needed = {toolsets.of(name) for name in tools} - {None}
    script = chat.Script.setup(alice, case.setup_topic) if case.setup_topic else None
    picked = set()
    for step in case.steps:
        messages, context = chat._first_messages(
            alice, None, step.message, TODAY, "{}", script=script
        )
        picked |= set(context.toolsets)
    assert needed <= picked


# --- The prompt budget ---


@pytest.fixture
def heavy(alice):
    """Term mode on (the term tool joins its toolset), a profile as big as the budget plans
    for and a question at the length limit."""
    set_term_mode(Actor.for_user(alice), True)
    padding = "x" * (toolsets.PROFILE_ALLOWANCE * gateway.CHARS_PER_TOKEN)
    profile = json.dumps({"padding": padding})
    question = ("Tell me about my money " * 60)[: chat.MAX_QUESTION]
    return alice, profile, question


def estimate(user, messages, keys):
    payload = {"messages": messages, "tools": chat.tools_for(user, keys)}
    return gateway.estimate_tokens(payload) + routing.GROQ_CHAT_MAX_TOKENS


def test_the_budget_leaves_a_follow_up_room_in_a_free_minute():
    assert routing.GROQ_CHAT_MAX_TOKENS == 1200
    assert toolsets.PROMPT_BUDGET + 1500 <= 8000


def test_every_combination_the_picker_can_produce_fits_the_budget(heavy, monkeypatch):
    """Any toolsets used earlier, in any order of the first two, and any one asked for with
    use_tools: the call stays under 6,500 estimated tokens with Groq's 2,000 max_tokens.
    (A set of toolsets sends the same tools in any order, so each set is estimated once; the
    question never changes, so its words are matched once.)"""
    user, profile, question = heavy
    messages, _ = chat._first_messages(user, None, question, TODAY, profile)
    prompt = gateway.estimate_tokens({"messages": messages})
    estimated, tokens_with = {}, chat._tokens_with

    def cached(user, prompt_tokens, keys):
        key = (prompt_tokens, frozenset(keys))
        if key not in estimated:
            estimated[key] = tokens_with(user, prompt_tokens, keys)
        return estimated[key]

    monkeypatch.setattr(chat, "_tokens_with", cached)
    monkeypatch.setattr(toolsets, "from_words", functools.cache(toolsets.from_words))
    sets_checked = {}
    keys = list(toolsets.TOOLSETS)
    checked = 0
    for size in range(len(keys) + 1):
        for earlier in itertools.combinations(keys, size):
            for first in {earlier[:2], earlier[1::-1]}:
                order = [*first, *[k for k in earlier if k not in first]]
                for requested in [(), *[(key,) for key in keys]]:
                    picked = chat.pick_toolsets(user, prompt, question, None, order, requested)
                    group = frozenset(picked)
                    if group not in sets_checked:
                        sets_checked[group] = estimate(user, messages, picked)
                    assert sets_checked[group] <= toolsets.PROMPT_BUDGET, picked
                    assert set(requested) <= set(picked)
                    checked += 1
    assert checked > 1000


def test_each_toolset_fits_on_its_own(heavy):
    """So use_tools never has to send a call over the budget."""
    user, profile, question = heavy
    messages, _ = chat._first_messages(user, None, question, TODAY, profile)
    for key in toolsets.TOOLSETS:
        assert estimate(user, messages, [key]) <= toolsets.PROMPT_BUDGET, key


def test_a_toolset_that_doesnt_fit_is_left_for_use_tools(heavy):
    user, profile, question = heavy
    messages, _ = chat._first_messages(user, None, question, TODAY, profile)
    prompt = gateway.estimate_tokens({"messages": messages})
    every = chat.pick_toolsets(user, prompt, question, None, list(toolsets.TOOLSETS))
    assert 0 < len(every) < len(toolsets.TOOLSETS)
    assert every[0] == "budgets"  # the most wanted first, then whatever still fits


def test_every_tool_together_would_not_fit(heavy):
    """Why toolsets exist: the old way (every tool on every call) is over the budget."""
    user, profile, question = heavy
    messages, _ = chat._first_messages(user, None, question, TODAY, profile)
    assert estimate(user, messages, list(toolsets.TOOLSETS)) > toolsets.PROMPT_BUDGET


# --- In a chat ---


def test_the_question_picks_the_toolsets_sent(ai_user, fake_llm):
    fake_llm.replies = [reply("Waiting for you to confirm.")]
    turn = ask(ai_user, "Set my dining budget to $60 a week")
    names = offered(fake_llm)
    assert names[: len(toolsets.CORE)] == list(toolsets.CORE) and names[-1] == "use_tools"
    assert "set_category_budget" in names and "add_goal" not in names
    assert turn.answer.toolsets == []  # offered, not used


def test_the_opening_page_picks_a_toolset(ai_user, fake_llm):
    fake_llm.replies = [reply("Which goal?")]
    ask(ai_user, "Change the date", page="goals")
    assert "update_goal" in offered(fake_llm)
    fake_llm.replies = [reply("Which one?")]
    ask(ai_user, "Change the date", page="settings")  # not a page that picks one
    assert "update_goal" not in offered(fake_llm, 1)


def test_toolsets_used_earlier_come_with_later_questions(ai_user, fake_llm):
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "get_runway", "{}")]),
        reply("About 4 months."),
    ]
    first = ask(ai_user, "How long will my savings last?")
    assert first.answer.toolsets == ["forecasts"]
    assert ChatMessage.objects.get(pk=first.answer.pk).toolsets == ["forecasts"]
    fake_llm.replies = [reply("Still about 4 months.")]
    ask(ai_user, "And with 6 months of spending?", first.conversation)
    assert "get_runway" in offered(fake_llm, 2)


def test_use_tools_loads_a_toolset_for_the_next_call(ai_user, fake_llm):
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "use_tools", '{"toolset": "goals"}')]),
        reply(tool_calls=[RawToolCall("c2", "get_goals_and_funds", "{}")]),
        reply("You have no goals yet."),
    ]
    turn = ask(ai_user, "How am I doing?")
    assert "get_goals_and_funds" not in offered(fake_llm, 0)
    assert "get_goals_and_funds" in offered(fake_llm, 1)
    sent = fake_llm.calls[1][3].messages
    loaded = json.loads(next(m for m in sent if m.get("tool_call_id") == "c1")["content"])
    assert loaded["toolset"] == "goals" and "add_goal" in loaded["tools"]
    # use_tools has no label of its own; the answer lists the tool that read.
    assert turn.answer.tools_used == ["Goals and sinking funds"]
    assert turn.answer.toolsets == ["goals"]


def test_use_tools_with_an_unknown_group_is_an_error(ai_user, fake_llm):
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "use_tools", '{"toolset": "budgets"}')]),
        reply("Ok."),
    ]
    ask(ai_user, "hello")
    context = chat._Context(pick={})
    assert chat._use_tools(ai_user, {"toolset": "nope"}, context) == {
        "error": "Unknown group. Groups: " + ", ".join(toolsets.TOOLSETS) + "."
    }
    # A turn kept from before toolsets (no pick) still loads what's asked for.
    found = chat._use_tools(ai_user, {"toolset": "budgets"}, context)
    assert context.toolsets == ["budgets"] and "get_budgets" in found["tools"]


def test_a_waiting_turn_keeps_its_toolsets(ai_user, fake_llm):
    from .test_chat_waits import with_limits

    fake_llm.replies = [
        with_limits(
            reply(tool_calls=[RawToolCall("c1", "use_tools", '{"toolset": "registered"}')]),
            "600s",
        ),
        reply("No room data yet."),
    ]
    waiting = ask(ai_user, "Set my dining budget to $60 a week")
    assert isinstance(waiting, chat.Waiting)
    state = json.loads(waiting.pending.state)
    assert state["toolsets"][:1] == ["registered"] and "budgets" in state["toolsets"]
    from django.core.cache import cache

    cache.clear()
    turn = chat.resume(ai_user, waiting.pending, TimeBudget(200))
    names = offered(fake_llm, 1)
    assert "get_contribution_room" in names and "set_category_budget" in names
    assert turn.answer.toolsets == ["registered"]


def test_the_chat_page_carries_the_opening_page(client, ai_user, fake_llm):
    client.force_login(ai_user)
    page = client.get(reverse("ai_chat") + "?from=budgets").content.decode()
    assert '<input type="hidden" name="page" value="budgets">' in page
    assert 'name="page"' not in client.get(reverse("ai_chat") + "?from=x").content.decode()
    fake_llm.replies = [reply("Which category?")]
    client.post(reverse("ai_chat"), {"message": "Change it", "page": "budgets"})
    assert "set_category_budget" in offered(fake_llm)


# --- Questions the app offers ---


def test_offered_questions_are_ones_the_chat_can_take():
    offered = [q for questions in toolsets.PAGE_QUESTIONS.values() for q in questions]
    offered += [q for questions in toolsets.FOLLOW_UPS.values() for q in questions]
    for question in offered:
        assert len(question) <= chat.MAX_QUESTION
        assert not scanner.scan(question), question
    assert set(toolsets.PAGE_QUESTIONS) <= set(toolsets.PAGES)
    # Every one is under a read tool that exists, told apart by its label in a saved answer.
    reads = {name for name in chat.TOOL_LABELS if name.startswith(("get_", "find_"))}
    assert set(toolsets.FOLLOW_UPS) <= reads
    assert len({chat.TOOL_LABELS[name] for name in reads}) == len(reads)


def test_follow_ups_come_from_what_the_answer_looked_at():
    found = toolsets.follow_ups(["get_spending", "get_budgets"])
    assert found[0] == "How does that compare with last month?"
    assert len(found) == toolsets.MAX_FOLLOW_UPS
    assert toolsets.follow_ups([None, "use_tools"]) == []


def test_a_question_already_asked_isnt_offered_again():
    asked = ["how does that  compare with LAST month?"]
    assert "How does that compare with last month?" not in toolsets.follow_ups(
        ["get_spending"], asked
    )
