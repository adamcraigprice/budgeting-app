"""Whether the AI can answer right now: a key its provider refused, or the month's limit used up
or nearly, in plain words with the button that fixes it. Pages with a question box say it before
a question is typed."""

from dataclasses import dataclass

from django.db.models import Avg, F
from django.urls import reverse

from apps.core import dates

from . import gateway, routing, services
from .connections import label
from .models import ChatMessage, ChatRole, LLMCredential

WARN_AT = 80  # percent of the month's limit
RECENT_QUESTIONS = 20
TYPICAL_QUESTION = 12_000  # tokens, until there are answers of the user's own to go by
PLENTY = 100_000  # tokens left that are enough for any question


@dataclass(frozen=True)
class Trouble:
    text: str
    label: str  # the button that fixes it
    url: str
    stops: bool = True  # the AI can't answer until then


@dataclass(frozen=True)
class Usage:
    """This month's tokens against the user's limit, also in questions like their last ones."""

    used: int
    cap: int
    question: int  # tokens a question takes
    answer: int  # tokens the gateway sets aside for the longest answer before it asks
    resets: str

    @property
    def percent(self):
        return min(100, self.used * 100 // self.cap)

    @property
    def warn_at(self):
        return self.cap * WARN_AT // 100

    @property
    def left(self):
        return max(0, self.cap - self.used)

    @property
    def questions_left(self):
        return self.left // self.question if self.left >= self.question + self.answer else 0

    @property
    def said(self):
        left = self.questions_left
        room = (
            f"room for about {_questions(left, 'more ')}" if left else "not enough for a question"
        )
        return (
            f"{self.used:,} of {self.cap:,} tokens used, {room}. It starts over on {self.resets}."
        )

    @property
    def in_questions(self):
        return (
            f"A question takes about {self.question:,} tokens, so the limit is about "
            f"{_questions(self.cap // self.question)} a month."
        )


def _resets():
    return dates.full(gateway.next_month())


def _questions(count, more=""):
    return f"{count:,} {more}question{'' if count == 1 else 's'}"


def _answers(user, current):
    """(the provider the chat would really ask, the working keys by provider)."""
    connected = services.connected_models(user)
    return routing.pick(current.provider, current.task_models, "chat", connected)[0], connected


def usage(user, current):
    answers = ChatMessage.objects.for_user(user).filter(role=ChatRole.ASSISTANT, tokens_in__gt=0)
    recent = answers.order_by("-created_at").values("tokens_in", "tokens_out")[:RECENT_QUESTIONS]
    found = recent.aggregate(each=Avg(F("tokens_in") + F("tokens_out")))["each"]
    return Usage(
        used=gateway.tokens_this_month(user),
        cap=current.monthly_token_cap,
        question=max(1000, int(round(found or TYPICAL_QUESTION, -3))),
        answer=routing.max_tokens("chat", provider=_answers(user, current)[0]),
        resets=_resets(),
    )


def limit(user, current):
    """The month's limit, once it's used up or nearly, or what's left of a small one can't fit
    another question; None before."""
    used, cap = gateway.tokens_this_month(user), current.monthly_token_cap
    nearly = used * 100 >= cap * WARN_AT
    if not nearly and cap - used >= PLENTY:
        return None
    now = usage(user, current)
    url = reverse("ai_activity")
    if not now.questions_left:
        text = "This month's AI limit is used up."
        if now.left >= 1000:
            text = (
                f"This month's AI limit has {now.left:,} tokens left, and a question needs about "
                f"{now.question + now.answer:,}."
            )
        return Trouble(f"{text} It starts over on {now.resets}.", "Raise the limit", url)
    if not nearly:
        return None
    left = _questions(now.questions_left, "more ")
    text = f"You've used {now.percent}% of this month's AI limit: room for about {left}."
    return Trouble(text, "Raise the limit", url, stops=False)


def trouble(user, current=None):
    """What stops the AI answering, or soon will; None when nothing does or AI is off."""
    current = current or services.settings_for(user)
    if not current.enabled:
        return None
    provider, connected = _answers(user, current)
    if provider in connected:
        return limit(user, current)
    refused = LLMCredential.objects.for_user(user).filter(provider=provider).first()
    if refused is None:
        text = "The AI has no key, so it can't answer until you add one."
        return Trouble(text, "Add a key", reverse("ai_settings"))
    text = f"{label(provider)} refused your key, so the AI can't answer until you replace it."
    return Trouble(text, "Replace the key", reverse("ai_key_replace", args=[refused.pk]))
