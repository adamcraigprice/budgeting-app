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
CORE = (
    "get_accounts",
    "get_spending",
    "get_income_expenses",
    "get_categories",
    "get_app_help",
)


@dataclass(frozen=True)
class Toolset:
    key: str
    # What it holds, for `use_tools`' description.
    about: str
    tools: tuple
    # Words in a question that pick it (case-insensitive).
    words: str


# Words for income and planned costs: they pick both the plan's adds and its items (to change).
PLAN_WORDS = (
    r"income|\bpay|paid|salary|wage|\bjob|co-?op|bonus|\braise|\brent\b|\bbills?\b|expense|"
    r"\bplan\b|phone|tuition|insurance|mortgage|loan"
)

# A purchase the user tells about, typed fast and without a "$": "spent 20 at walmart", "coffee 4
# on my card", "add lunch 14.50". A bare number counts only where an amount would end ("14.50 on
# lunch"), so "3 trips" doesn't, and not in a question ("how much did I spend ...").
AMOUNT = (
    r"(?<![\d.])\$?\d{1,3}(?:,?\d{3})*(?:\.\d{1,2})?(?![\d%])"
    r"(?=\s*(?:\Z|[$,.;!)]|(?:bucks|dollars?|cad|usd|cash|for|on|at|in|from|to|with|and|today|"
    r"yesterday|this|last)\b))"
)
TELLING = (
    r"\A(?!\W*(?:(?:ok|okay|so|and|but|hey|hi|well|please)\W+)*(?:how|what|when|where|which|who|why|"
    r"did|do|does|have|has|had|can|could|should|would|will|is|are|am|was|were|if|show|list|find|"
    r"compare|tell)\b)(?!.*\bif\b)"
)
MONTHS = r"jan|feb|mar|apr|may|june?|july?|aug|sep|oct|nov|dec"
TOLD = (
    TELLING + r"[^?\n]{0,80}?\b(?:(?:paid|spent|bought|tipped)\b[^.?!]{0,30}?|"
    r"(?:received|got)\b[^.?!]{0,12}?)"
    + AMOUNT
    + "|"
    # What it was and the amount, and nothing before them that says to set or change something.
    + TELLING
    + r"\W*(?!(?:set|make|change|raise|lower|increase|decrease|cut|cap|limit|budget|save|"
    r"saving|put|move|transfer|delete|remove|rename|goal|tighten|add|spend|only|plan|rent|tfsa|rrsp|"
    rf"fhsa|room|target|tuition|income|salary|pay|update|push|start|turn|trip|term|(?:{MONTHS})\w*)\b)"
    r"(?!(?:\w+ ){0,2}(?:is|are|have|owe|earn|budget|goal|fund|limit|balance|room)\b)(?:[a-z][a-z'&-]* ){1,3}"
    + AMOUNT
    + "|"
    r"(?<!if i )\b(?:add|record|enter)\b(?![^?!]*\b(?:goals?|funds?|budgets?|income|categor\w*|"
    r"accounts?|bills?|expenses?|terms?|trips?|sav\w+|subscri\w*|every|monthly|weekly|month|year|room|"
    r"contribut\w*|to my)\b)[^.?!]{0,30}?" + AMOUNT
)

TOOLSETS = {
    toolset.key: toolset
    for toolset in (
        Toolset(
            "budgets",
            "safe to spend, can I afford a purchase, budgets, this week's tightening caps, setting "
            "a category budget",
            ("get_safe_to_spend", "get_budgets", "get_week_tightening", "set_category_budget"),
            r"budget|tighten|over ?spen|\bcaps?\b|\blimit|cut back|spend less|safe(?:ly)?\b|"
            r"only spend|spend (?:only|at most|no more)|afford|splurge|treat myself|"
            r"\bcan i (?:still )?(?:buy|get|spend|cover)\b|\benough (?:money|cash|left|for|to)\b|"
            r"(?:left|have) to spend|until (?:my )?(?:next )?pay",
        ),
        Toolset(
            "plan",
            "adding income or a planned cost",
            ("add_income_period", "add_recurring_expense"),
            PLAN_WORDS + r"|\bnew\b|subscri|netflix|spotify",
        ),
        Toolset(
            "plan_items",
            "the plan's income and recurring expenses, changing or ending one",
            ("get_plan_items", "update_plan_item", "end_plan_item"),
            PLAN_WORDS + r"|\bquit|goes up|went up|going up|\bends?\b|ending|\bstop|no longer|"
            r"anymore|\bchange|\bgym|membership|(?<!\bif i )\bcancel|unsubscri",
        ),
        Toolset(
            "subscriptions",
            "subscriptions and detected recurring charges",
            ("get_subscriptions", "add_detected_expense"),
            r"subscri|recurring|detected|netflix|spotify|\bgym|membership",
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
            "savings goals and sinking funds, adding or changing one",
            ("get_goals_and_funds", "add_goal", "update_goal", "add_fund"),
            r"goal|\bsav(?:e|ing) (?:up )?(?:\$|for|towards?)|sinking|\bfunds?\b|target|"
            r"put (?:aside|away|by)|emergency|set aside",
        ),
        Toolset(
            "transactions",
            "finding transactions, recategorizing them, money moved between the user's own "
            "accounts, labelling an e-transfer person",
            (
                "find_transactions",
                "set_transaction_category",
                "set_own_account_matches",
                "set_merchant_label",
                "delete_merchant_label",
            ),
            r"transaction|merchant|purchase|bought|\bcharge|\bspen[dt] (?:at|on (?:my|the|an?))\b|"
            r"\b(?:did|have) i (?:buy|order|get)\b|\buber|amazon|"
            r"\bwhen did|\bhow many times|one-?off|recategori|e-?transfer|interac|\btransfer|"
            r"\b(?:between|from) my\b[^.?!]{0,40}\baccounts?\b|"
            r"\b(?:put|move) (?:all|every|my|the|those|these|that)\b|\blabel",
        ),
        Toolset(
            "entries",
            "adding a transaction the user tells you about, like cash they spent",
            ("add_transaction",),
            r"\bcash\b|\blog\b|"
            r"\bi (?:just |also )?(?:paid|spent|bought|tipped|received|got)\b[^.?!]{0,30}\$|"
            r"\b(?:add|record|enter)\b[^.?!]{0,30}\b(?:transaction|purchase|payment)|" + TOLD,
        ),
        Toolset(
            "trips",
            "trips and one-off spending",
            ("get_trips", "add_trip", "update_trip", "set_transaction_one_off"),
            r"\btrips?\b|vacation|holiday|getaway|\btravel(?:l?ing|l?ed)\b|one-?offs?\b|"
            r"\bunmark|\baway (?:from|in|to|for)\b",
        ),
        Toolset(
            "accounts",
            "investment holdings by security type and returns",
            ("get_holdings", "get_investment_returns"),
            r"holding|invest|stock|\betf|portfolio|\bfunds? i (?:own|hold)|\breturns?\b|"
            r"\bgains?\b|\bxirr|\bperform|\b(?:tfsa|fhsa|rrsp)s? (?:make|made|lose|lost|earn\w*|"
            r"grow\w*|grew|do|doing|done)\b",
        ),
        Toolset(
            "manual_accounts",
            "adding, changing or archiving an account, recording a balance",
            ("add_account", "update_account", "end_account", "set_account_balance"),
            r"\baccounts?\b|\bbalance|chequing|checking|savings account|credit card|"
            r"line of credit|\bloan\b|\bvisa\b|mastercard|\bclosed\b",
        ),
        Toolset(
            "categories",
            "adding, renaming or archiving a category",
            ("add_category", "update_category", "end_category"),
            r"\b(?:add|new|create|make|rename|archive|hide|remove)\b[^.?!]{0,30}\bcategor|"
            r"\bcategor\w*[^.?!]{0,30}\b(?:called|named|rename|archive)|\brename",
        ),
        Toolset(
            "registered",
            "TFSA, FHSA and RRSP room, FHSA details, tuition",
            (
                "get_contribution_room",
                "set_contribution_room",
                "set_fhsa_details",
                "set_tuition_year",
                "delete_room_or_tuition",
            ),
            r"tfsa|fhsa|rrsp|contribut|\broom\b|tuition|t2202|\bnoa\b|notice of assessment",
        ),
        Toolset(
            "terms",
            "co-op and school terms, adding or changing one, term mode",
            ("get_terms", "add_term", "update_term", "set_term_mode"),
            r"\bterms?\b|school|semester|student|\bstudy|studying",
        ),
        Toolset(
            "deletes",
            "deleting a row by its ref",
            ("delete_item",),
            r"\bdelet|\bremov|get rid of|\berase|\bscrap|\bwipe",
        ),
    )
}
WORDS = {key: re.compile(toolset.words, re.IGNORECASE) for key, toolset in TOOLSETS.items()}

# The page the chat was opened from (`?from=` on the chat's URL) and the toolset it brings.
PAGES = {
    "budgets": "budgets",
    "plan": "plan_items",
    "subscriptions": "subscriptions",
    "recurring": "subscriptions",
    "goals": "goals",
    "funds": "goals",
    "runway": "forecasts",
    "scenarios": "forecasts",
    "transactions": "transactions",
    "holdings": "accounts",
    "accounts": "manual_accounts",
    "categories": "categories",
    "labels": "transactions",
    "room": "registered",
    "tuition": "registered",
    "terms": "terms",
    # The rest of the keys `core.navigation` gives the assistant panel, so every section's
    # pages bring the tools closest to what they show.
    "home": "budgets",
    "insights": "budgets",
    "trends": "forecasts",
    "trips": "trips",
    "net_worth": "accounts",
    "returns": "accounts",
    "imports": "transactions",
    "connections": "manual_accounts",
    "settings": "terms",
}

# Starter questions the assistant panel offers while it's empty, by the section the page is
# in. A starter only fills the question box (one ending in a space is for the user to
# finish); nothing is sent until they press Ask.
STARTERS = {
    "home": (
        "How am I doing this month?",
        "What can I safely spend this week?",
        "What changed in my spending this month?",
    ),
    "spending": (
        "What changed in my spending this month?",
        "Where did I spend the most last month?",
        "Set a monthly budget for ",
    ),
    "plan": (
        "How long would my savings last?",
        "What if I spent $100 less a month on dining?",
        "Add a savings goal for ",
    ),
    "accounts": (
        "What's my net worth, and how is it split?",
        "How have my income and expenses compared over the last 3 months?",
        "Add an account for ",
    ),
    "settings": (
        "How do I switch AI keys?",
        "How do I link my bank?",
        "What does the AI see?",
    ),
}
# The section each page key sits in; a page with no key gets Home's starters.
SECTIONS = {
    "home": ("home",),
    "spending": ("transactions", "budgets", "insights", "trends", "categories", "labels"),
    "plan": (
        "plan",
        "goals",
        "funds",
        "recurring",
        "subscriptions",
        "runway",
        "scenarios",
        "trips",
        "terms",
        "room",
        "tuition",
    ),
    "accounts": ("accounts", "holdings", "net_worth", "returns", "imports", "connections"),
    "settings": ("settings",),
}
SECTION_OF = {page: section for section, pages in SECTIONS.items() for page in pages}


def starters_for(page=None):
    """The starter questions for the page the panel is open on."""
    return STARTERS[SECTION_OF.get(page or "", "home")]


# One-tap questions on a page itself (`{% ask_about %}`), by its key: what the page shows
# answered, not repeated. The app wrote them, so pressing one asks it.
PAGE_QUESTIONS = {
    "budgets": (
        "Where could I cut back for the rest of the month?",
        "Tighten my budget this week.",
    ),
    "trends": (
        "What changed in my spending compared with last month?",
        "Where did I spend the most over the last 3 months?",
    ),
    "recurring": (
        "Which subscriptions cost me the most in a year?",
        "Can I cover my bills until my next pay?",
    ),
    "goals": (
        "Am I on track for my savings goals?",
        "What would it take to reach my goals sooner?",
    ),
    "runway": (
        "How could I make my savings last longer?",
        "What if I spent $100 less a month on dining?",
    ),
    "net_worth": ("How is my net worth split?", "How long would my savings last?"),
}

# What to ask next, by the read tool an answer used. Each stands on its own, since the toolsets
# it needs come from its words and from the chat's earlier questions.
FOLLOW_UPS = {
    "get_spending": (
        "How does that compare with last month?",
        "What were my biggest purchases this month?",
        "Where could I cut back?",
    ),
    "get_safe_to_spend": (
        "Where could I cut back for the rest of the month?",
        "Can I cover my bills until my next pay?",
    ),
    "get_budgets": (
        "Where could I cut back for the rest of the month?",
        "Tighten my budget this week.",
    ),
    "get_week_tightening": ("Set those caps as my budgets.",),
    "get_income_expenses": (
        "What changed in my spending this month?",
        "How long would my savings last?",
    ),
    "get_accounts": ("How long would my savings last?", "Am I on track for my savings goals?"),
    "get_runway": (
        "What if I spent $100 less a month on dining?",
        "Where could I cut back?",
    ),
    "get_scenario": ("How long would my savings last with that?",),
    "get_goals_and_funds": ("What would it take to reach my goals sooner?",),
    "get_plan_items": ("Can I cover my bills until my next pay?",),
    "get_subscriptions": (
        "Which subscriptions cost me the most in a year?",
        "What if I cancelled the priciest one?",
    ),
    "find_transactions": ("How much is that in total this year?",),
    "get_trips": ("How much did my trips cost this year?",),
}
MAX_FOLLOW_UPS = 3


def follow_ups(tools, asked=()):
    """Up to MAX_FOLLOW_UPS questions to offer under an answer that used `tools` (names), without
    those already `asked` in the chat. A scenario's own come alone: what else the answer read was
    for it."""
    tools = ["get_scenario"] if "get_scenario" in tools else tools
    said = {" ".join(text.split()).casefold() for text in asked}
    offered = []
    for name in tools:
        for question in FOLLOW_UPS.get(name, ()):
            if question.casefold() not in said and question not in offered:
                offered.append(question)
    return offered[:MAX_FOLLOW_UPS]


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
    """Toolsets the text's words pick, the earliest mention first, and of those as early the one
    that adds a purchase ("bought groceries for 45" also finds transactions). A delete ("delete
    the rent expense") needs the plan's items, not its adds: the words leave `plan` out then, so
    the room goes to the read tools that hand out refs."""
    found = []
    for key, pattern in WORDS.items():
        match = pattern.search(text or "")
        if match:
            found.append((match.start(), key != "entries", list(TOOLSETS).index(key), key))
    keys = [key for *_, key in sorted(found)]
    if "deletes" in keys:
        keys = [key for key in keys if key != "plan"]
    return keys


def candidates(question, page=None, earlier=(), requested=(), topic=()):
    """The toolsets this call may get, most wanted first: those asked for with `use_tools`
    (the latest first), the setup chat's open topic's (`topic`, `ai.setup`), the opening
    page's, the question's words', then those used earlier in the chat (`earlier`, the newest
    first). Unknown keys are dropped."""
    order = [*requested, *topic, PAGES.get(page or ""), *from_words(question), *earlier]
    picked = []
    for key in order:
        if key in TOOLSETS and key not in picked:
            picked.append(key)
    return picked
