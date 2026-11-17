"""The guided "Set up with AI" chat (decisions.md, "Toolsets picked in Python to fit the free
tier; a topic-by-topic setup chat"). One `Conversation` of kind setup per user goes topic by
topic: accounts, income, bills, budgets, goals, trips, then school terms and contribution room when
they apply. Each topic opens with a message the app writes (no AI call); its questions send
only that topic's toolsets first, a short prompt addition and the messages since it opened;
the AI proposes, the user confirms, then Next (or Skip) moves on, decided here in Python.

A topic is done when the user's own rows fill it (like the getting-started checklist) or the
user pressed Next on it; skipped when they pressed Skip. Nothing here writes a user's money
rows: only the conversation, its opening messages and its state."""

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime

from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction

from apps.banking.models import Account, AccountType
from apps.budgets.models import Budget, FundKind, SinkingFund
from apps.planning.models import ContributionRoom, IncomePeriod, RecurringExpense, Term, Trip
from apps.users.services import term_mode_on

from .models import ChatMessage, ChatRole, Conversation, ConversationKind, PendingTurn

TITLE = "Set up with AI"

REGISTERED_TYPES = (AccountType.TFSA, AccountType.FHSA, AccountType.RRSP)


def _count(model, user, **filters):
    return model.objects.for_user(user).filter(**filters).count()


def _plural(n, word, many=None):
    return f"{n} {word if n == 1 else (many or word + 's')}"


@dataclass(frozen=True)
class Topic:
    key: str
    title: str
    # Toolsets this topic's questions get first (`ai.toolsets` keys).
    toolsets: tuple
    # What the AI should do in this topic, added to the system prompt.
    prompt: str
    # The opening message when nothing is filled in yet, and when something is (`{have}`: the
    # user's own counts, in words).
    opener: str
    opener_filled: str = ""

    def filled(self, user):
        return bool(self.have(user))

    def have(self, user):
        """What the user already has for this topic, in words ("" for nothing)."""
        return HAVE[self.key](user)

    def applies(self, user):
        return APPLIES.get(self.key, lambda user: True)(user)

    def opening(self, user):
        have = self.have(user)
        if have and self.opener_filled:
            return self.opener_filled.format(have=have)
        return self.opener


def _accounts(user):
    n = _count(Account, user, archived=False)
    return _plural(n, "account") if n else ""


def _income(user):
    n = _count(IncomePeriod, user)
    return _plural(n, "income period") if n else ""


def _bills(user):
    n = _count(RecurringExpense, user)
    return _plural(n, "recurring expense") if n else ""


def _budgets(user):
    n = _count(Budget, user)
    return _plural(n, "budget") if n else ""


def _goals(user):
    goals = _count(SinkingFund, user, kind=FundKind.GOAL, archived=False)
    funds = _count(SinkingFund, user, kind=FundKind.FUND, archived=False)
    found = [_plural(goals, "goal")] * bool(goals) + [_plural(funds, "sinking fund")] * bool(funds)
    return " and ".join(found)


def _trips(user):
    n = _count(Trip, user)
    return _plural(n, "trip") if n else ""


def _school(user):
    # Filled once term mode is on with a term in it; a non-student skips it.
    n = _count(Term, user)
    return _plural(n, "term") if n and term_mode_on(user) else ""


def _room(user):
    n = _count(ContributionRoom, user)
    return _plural(n, "contribution room entry", "contribution room entries") if n else ""


HAVE = {
    "accounts": _accounts,
    "income": _income,
    "bills": _bills,
    "budgets": _budgets,
    "goals": _goals,
    "trips": _trips,
    "school": _school,
    "room": _room,
}

# Topics that don't always apply: contribution room only with a TFSA, FHSA or RRSP account.
APPLIES = {
    "room": lambda user: (
        Account.objects.for_user(user).filter(archived=False, type__in=REGISTERED_TYPES).exists()
    ),
}

TOPICS = (
    Topic(
        "accounts",
        "Accounts",
        ("manual_accounts",),
        "Add the accounts they name (add_account), each with its balance when they give one. "
        "Linking a bank through Plaid is done on the Bank connections page, never by you.",
        "Let's start with your accounts. Which do you have (chequing, savings, credit cards, "
        "loans, TFSA, FHSA, RRSP), and about how much is in each? I'll propose them for you to "
        "confirm. To link a bank through Plaid instead, use Bank connections; I can't do that "
        "part.",
        "You have {have} in the app already. Tell me about any account to add, change or "
        "close, or press Next.",
    ),
    Topic(
        "income",
        "Income",
        ("plan", "plan_items"),
        "Add each pay or other income they describe (add_income_period): amount, before or "
        "after tax, how often, from when, and until when if it ends.",
        "Next, your income. What are you paid, how often, and from when? Say whether it's "
        "before or after tax, and when it ends if it does (a co-op term or a contract).",
        "You have {have} in the plan already. Tell me about any pay that's new, changing or "
        "ending, or press Next.",
    ),
    Topic(
        "bills",
        "Bills and subscriptions",
        ("plan", "subscriptions", "plan_items"),
        "Add the bills and subscriptions they describe (add_recurring_expense). Call "
        "get_subscriptions to offer the recurring charges the app detected, and add the ones "
        "they want (add_detected_expense).",
        "Now your bills and subscriptions: rent, phone, insurance, streaming and so on. Tell "
        "me what each costs and how often, or ask me to check the recurring charges the app "
        "found in your transactions.",
        "You have {have} in the plan already. Tell me about any bill to add or change, ask me "
        "to check the recurring charges the app found, or press Next.",
    ),
    Topic(
        "budgets",
        "Budgets",
        ("budgets",),
        "Set the budgets they ask for (set_category_budget), one per category. If they're "
        "unsure, quote their recent spending in a category from the profile or get_spending.",
        "Let's set some budgets. Which categories do you want to keep an eye on, and how much "
        "a day, week or month? I can tell you what you've spent in each lately.",
        "You have {have} already. Tell me about any budget to add or change, or press Next.",
    ),
    Topic(
        "goals",
        "Goals and sinking funds",
        ("goals",),
        "Add the savings goals (add_goal: amount and date) and sinking funds for costs that "
        "come round regularly (add_fund) they describe.",
        "Any savings goals (a trip, a laptop, an emergency fund), or sinking funds for costs "
        "that come round each year, like car insurance or gifts? Tell me the amount and when "
        "you need it.",
        "You have {have} already. Tell me about any to add or change, or press Next.",
    ),
    Topic(
        "trips",
        "Trips",
        ("trips",),
        "Add the trips they describe (add_trip: a name, first and last day). Spending in a "
        "trip's dates is left out of forecasts as one-off spending.",
        "Any trips coming up, or ones from the last year? Tell me where and the first and last "
        "day, and what you spend in those dates stays out of your forecasts. If not, press "
        "Skip.",
        "You have {have} already. Tell me about any trip to add or change, or press Next.",
    ),
    Topic(
        "school",
        "School terms and tuition",
        ("terms", "registered"),
        "Only for a student or co-op student: propose turning term mode on (set_term_mode) if "
        "it's off, then each term they describe (add_term) and a year's tuition "
        "(set_tuition_year). If they say they aren't a student, tell them to press Skip.",
        "Are you a student, or do you do co-op terms? If so, tell me each term's dates and "
        "I'll set up term mode and the terms, and a year's tuition if you like. If not, press "
        "Skip.",
        "You have {have} already. Tell me about any term or tuition to add or change, or press "
        "Next.",
    ),
    Topic(
        "room",
        "Contribution room",
        ("registered",),
        "Record the TFSA, FHSA or RRSP room they give (set_contribution_room), each for its "
        "year. Their notice of assessment or CRA My Account shows it.",
        "Last, your TFSA, FHSA or RRSP contribution room. Your notice of assessment or CRA My "
        "Account shows it. Tell me each account's room and the year, and I'll propose it.",
        "You have {have} already. Tell me about any room to add or change, or press Next.",
    ),
)
BY_KEY = {topic.key: topic for topic in TOPICS}

FINISHED = (
    "That's every topic. You can reopen any of them from the list, or ask me about your "
    "money in the chat."
)

PROMPT = """

Guided setup, one topic at a time. This topic: {title}. {prompt} Ask at most two short \
questions at a time, then propose the topic's changes together. Stay on this topic; the user \
moves on with the Next or Skip buttons."""


@dataclass
class State:
    """Where a setup chat is: the open topic (None when every topic is done or skipped), when
    it opened (an ISO time: its history starts there), and the topics done or skipped."""

    topic: str | None = None
    since: str = ""
    done: list = field(default_factory=list)
    skipped: list = field(default_factory=list)

    @classmethod
    def load(cls, conversation):
        try:
            data = json.loads(conversation.setup_state or "{}")
        except ValueError:
            data = {}
        topic = data.get("topic")
        return cls(
            topic=topic if topic in BY_KEY else None,
            since=str(data.get("since") or ""),
            done=[key for key in data.get("done", []) if key in BY_KEY],
            skipped=[key for key in data.get("skipped", []) if key in BY_KEY],
        )

    def dump(self):
        return json.dumps(asdict(self))


def conversation_for(user):
    """request.user's setup chat, or None before they start one."""
    return (
        Conversation.objects.for_user(user)
        .filter(kind=ConversationKind.SETUP)
        .order_by("created_at")
        .first()
    )


def topics_for(user):
    """The topics that apply to this user, in order."""
    return [topic for topic in TOPICS if topic.applies(user)]


def _settled(user, state, topic):
    return topic.key in state.done or topic.key in state.skipped or topic.filled(user)


def status(user, state):
    """Each applicable topic for the page's list: key, title, status (current, done,
    skipped or todo) and what the user has for it in words."""
    rows = []
    for topic in topics_for(user):
        have = topic.have(user)
        if topic.key == state.topic:
            shown = "current"
        elif topic.key in state.done or have:
            shown = "done"
        elif topic.key in state.skipped:
            shown = "skipped"
        else:
            shown = "todo"
        rows.append({"key": topic.key, "title": topic.title, "status": shown, "have": have})
    return rows


def finished(user):
    """Every applicable topic is done (filled in, or Next pressed) or skipped: the
    checklist's "Set up with AI" step."""
    found = conversation_for(user)
    state = State.load(found) if found else State()
    return all(_settled(user, state, topic) for topic in topics_for(user))


def current_topic(conversation):
    """The open topic of a setup chat (None for a chat, or a setup with none open)."""
    if conversation is None or conversation.kind != ConversationKind.SETUP:
        return None
    return BY_KEY.get(State.load(conversation).topic)


def since(conversation):
    """When a setup chat's open topic began (its history starts there), or None."""
    if conversation is None or conversation.kind != ConversationKind.SETUP:
        return None
    found = State.load(conversation).since
    try:
        return datetime.fromisoformat(found) if found else None
    except ValueError:
        return None


def prompt_addition(topic):
    return PROMPT.format(title=topic.title, prompt=topic.prompt)


def _say(user, conversation, text):
    return ChatMessage.objects.create(
        user=user, conversation=conversation, role=ChatRole.ASSISTANT, content=text
    )


def _open(user, conversation, state, topic):
    """Opens `topic` (None: the end) with the app's own message, which starts its history."""
    text = topic.opening(user) if topic else FINISHED
    said = _say(user, conversation, text)
    state.topic = topic.key if topic else None
    state.since = said.created_at.isoformat()
    conversation.setup_state = state.dump()
    conversation.save(update_fields=["setup_state", "updated_at"])


def _next_open(user, state, after=None):
    """The first applicable topic after `after` (from the start when None) that isn't
    settled, wrapping round to any left before it; None when all are."""
    topics = topics_for(user)
    keys = [topic.key for topic in topics]
    start = keys.index(after) + 1 if after in keys else 0
    for topic in topics[start:] + topics[:start]:
        if topic.key != after and not _settled(user, state, topic):
            return topic
    return None


def start(user):
    """request.user's setup chat, started (with its first open topic) if it wasn't."""
    with db_transaction.atomic():
        found = conversation_for(user)
        if found is not None:
            return found
        found = Conversation.objects.create(user=user, title=TITLE, kind=ConversationKind.SETUP)
        state = State()
        _open(user, found, state, _next_open(user, state))
    return found


def move(user, conversation, action, key=""):
    """Next (the open topic is done), Skip (it's skipped) or Open (reopen `key`, any
    applicable topic). Refused while a question waits in the chat, since that turn was asked
    in the open topic. Raises ValidationError for anything else."""
    if conversation.kind != ConversationKind.SETUP:
        raise ValidationError("That isn't the setup chat.")
    if PendingTurn.objects.for_user(user).filter(conversation=conversation).exists():
        raise ValidationError("Wait for the AI's answer, or cancel the question, first.")
    state = State.load(conversation)
    if action == "open":
        topic = BY_KEY.get(key)
        if topic is None or not topic.applies(user):
            raise ValidationError("Pick a topic from the list.")
        if topic.key == state.topic:
            return state
        state.done = [k for k in state.done if k != topic.key]
        state.skipped = [k for k in state.skipped if k != topic.key]
        with db_transaction.atomic():
            _open(user, conversation, state, topic)
        return state
    if action not in ("next", "skip") or state.topic is None:
        raise ValidationError("There's no topic open to move on from.")
    if action == "next" and state.topic not in state.done:
        state.done.append(state.topic)
    if action == "skip" and state.topic not in state.skipped:
        state.skipped.append(state.topic)
    with db_transaction.atomic():
        _open(user, conversation, state, _next_open(user, state, state.topic))
    return state
