"""Toolsets: the chat's tools in groups, so one call sends only some of them (decisions.md,
"Toolsets picked in Python to fit the free tier"). About 45 tool schemas would pass Groq's free
8,000 tokens a minute by themselves, and Groq counts the prompt plus max_tokens up front.

Every call sends the core reads plus the toolsets picked here in Python, with no extra AI call.
`candidates` orders them: a toolset the model asked for with `use_tools`, then the page the chat
was opened from, then the question's words (the earliest mention first), then toolsets used
earlier in the chat (the newest first). `chat` adds them in that order while the call's
estimated tokens, with Groq's max_tokens, stay within PROMPT_BUDGET; a test checks that every
combination fits and that each toolset fits on its own.

This module holds only names and words; the schemas live in `chat` and `ai.kinds`."""

import re
from dataclasses import dataclass

# The most one chat call may be estimated at (the gateway's estimate of messages and tools,
# plus Groq's chat max_tokens), so a call always fits a free-tier minute with room for a
# follow-up.
PROMPT_BUDGET = 6500
# The profile's share the budget test plans for (estimated tokens): above the richest planted
# profile in the leak tests.
PROFILE_ALLOWANCE = 1100

# Read tools every call gets (`use_tools` is added by the chat).
CORE = ("get_accounts", "get_spending", "get_income_expenses", "get_categories")


@dataclass(frozen=True)
class Toolset:
    key: str
    # What it holds, for `use_tools`' description.
    about: str
    tools: tuple
    # Words in a question that pick it (case-insensitive).
    words: str


TOOLSETS = {
    toolset.key: toolset
    for toolset in (
        Toolset(
            "budgets",
            "budgets, this week's tightening caps, setting a category budget",
            ("get_budgets", "get_week_tightening", "set_category_budget"),
            r"budget|tighten|over ?spen|\bcaps?\b|\blimit|cut back|spend less|safe to spend",
        ),
        Toolset(
            "plan",
            "the plan's income and recurring expenses, subscriptions, adding income or a "
            "planned cost",
            ("get_plan_items", "get_subscriptions", "add_income_period", "add_recurring_expense"),
            r"income|\bpay|paid|salary|wage|\bjob|co-?op|bonus|\braise|\brent\b|\bbills?\b|"
            r"subscri|recurring|expense|\bplan\b|phone|tuition|insurance|mortgage|loan|"
            r"\bgym|membership|netflix|spotify",
        ),
        Toolset(
            "forecasts",
            "runway (how long savings last) and what-if scenarios",
            ("get_runway", "get_scenario"),
            r"runway|\blast\b|run(?:s)? out|what if|what happens|afford|scenario|forecast|"
            r"\bif i\b",
        ),
        Toolset(
            "goals",
            "savings goals and sinking funds, adding or changing a goal",
            ("get_goals_and_funds", "add_goal", "update_goal"),
            r"goal|\bsav(?:e|ing) (?:up )?(?:\$|for|towards?)|sinking|\bfunds?\b|target|"
            r"put (?:aside|away|by)|emergency",
        ),
        Toolset(
            "transactions",
            "finding saved transactions by date, category, merchant or kind",
            ("find_transactions",),
            r"transaction|merchant|purchase|bought|\bcharge|spent at|\buber|amazon|"
            r"\bwhen did|\bhow many times|one-?off",
        ),
        Toolset(
            "accounts",
            "investment holdings by security type",
            ("get_holdings",),
            r"holding|invest|stock|\betf|portfolio|\bfunds? i (?:own|hold)",
        ),
        Toolset(
            "registered",
            "TFSA, FHSA and RRSP contribution room, co-op and school terms",
            ("get_contribution_room", "get_terms"),
            r"tfsa|fhsa|rrsp|contribut|\broom\b|\bterms?\b|school|semester|tuition",
        ),
    )
}
WORDS = {key: re.compile(toolset.words, re.IGNORECASE) for key, toolset in TOOLSETS.items()}

# The page the chat was opened from (`?from=` on the chat's URL) and the toolset it brings.
PAGES = {
    "budgets": "budgets",
    "plan": "plan",
    "subscriptions": "plan",
    "goals": "goals",
    "funds": "goals",
    "runway": "forecasts",
    "scenarios": "forecasts",
    "transactions": "transactions",
    "holdings": "accounts",
    "accounts": "accounts",
    "room": "registered",
    "terms": "registered",
}

OF_TOOL = {name: toolset.key for toolset in TOOLSETS.values() for name in toolset.tools}


def of(tool_name):
    """The toolset holding a tool, or None for the core reads and `use_tools`."""
    return OF_TOOL.get(tool_name)


def tool_names(keys):
    """The core reads, then each toolset's tools in the order given (no repeats)."""
    names = list(CORE)
    for key in keys:
        names += [name for name in TOOLSETS[key].tools if name not in names]
    return names


def from_words(text):
    """Toolsets the text's words pick, the earliest mention first."""
    found = []
    for key, pattern in WORDS.items():
        match = pattern.search(text or "")
        if match:
            found.append((match.start(), list(TOOLSETS).index(key), key))
    return [key for _, _, key in sorted(found)]


def candidates(question, page=None, earlier=(), requested=()):
    """The toolsets this call may get, most wanted first: those asked for with `use_tools`
    (the latest first), the opening page's, the question's words', then those used earlier
    in the chat (`earlier`, the newest first). Unknown keys are dropped."""
    order = [*requested, PAGES.get(page or ""), *from_words(question), *earlier]
    picked = []
    for key in order:
        if key in TOOLSETS and key not in picked:
            picked.append(key)
    return picked
