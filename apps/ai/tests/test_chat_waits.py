"""Chat turns and the provider's rate limits: a wait that fits the turn's time is slept in the
request (and told to the page), a longer one keeps the turn as a PendingTurn the browser
resumes without redoing tool calls, and a daily limit is still an error unless the other free
provider can take the turn on. The model is `fake_llm`; nothing reaches a provider."""

import json
from dataclasses import replace
from datetime import date, timedelta

import pytest
from django.core.cache import cache
from django.utils import timezone

from apps.ai import chat, ratelimits
from apps.ai.models import (
    AIProposal,
    AISettings,
    ChatMessage,
    Conversation,
    PendingTurn,
    ProposalBundle,
)
from apps.ai.providers import RateLimited as ProviderRateLimited
from apps.ai.providers import RawToolCall
from apps.core.timebudget import TimeBudget

from .conftest import CF_ACCOUNT, CF_TOKEN, make_key, reply
from .test_proposals import RENT

pytestmark = pytest.mark.django_db

TODAY = date(2026, 10, 24)
QUESTION = "Rent is $795 a month from January to April"


def headers(reset, remaining="0"):
    return ratelimits.parse_headers(
        {
            "x-ratelimit-limit-tokens": "8000",
            "x-ratelimit-remaining-tokens": remaining,
            "x-ratelimit-reset-tokens": reset,
        }
    )


def with_limits(answer, reset):
    """A reply whose headers say the minute's 8,000 tokens are used up until `reset`."""
    return replace(answer, limits=headers(reset))


def propose_rent():
    return reply(tool_calls=[RawToolCall("c1", "add_recurring_expense", json.dumps(RENT))])


def ask(user, conversation=None, seconds=chat.TURN_SECONDS, on_wait=None):
    return chat.ask(user, conversation, QUESTION, TimeBudget(seconds), TODAY, on_wait)


def test_a_wait_that_fits_is_slept_and_told_to_the_page(ai_user, fake_llm):
    # Round 1 leaves 0 of 8,000 tokens, full in 60s: round 2 waits ~40s (its estimate, about
    # 3,600 for the prompt and tools, + 2,000), which fits the turn's 200s with a call's 65s
    # to spare.
    fake_llm.replies = [with_limits(propose_rent(), "60s"), reply("Proposed your rent.")]
    told = []
    turn = ask(ai_user, on_wait=lambda seconds, reason: told.append((seconds, reason)))
    assert isinstance(turn, chat.Turn) and turn.answer.content == "Proposed your rent."
    assert len(fake_llm.sleeps) == 1 and 20 < fake_llm.sleeps[0] < 60
    [(seconds, reason)] = told
    assert seconds == fake_llm.sleeps[0]
    assert reason == (
        "Your Groq plan allows 8,000 tokens a minute, and each AI step is counted against it "
        "up front. Waiting for it to refill."
    )
    assert not PendingTurn.objects.exists()


def test_a_longer_wait_keeps_the_turn_and_resume_finishes_it(ai_user, fake_llm, monkeypatch):
    calls = []
    real_draft = chat.proposals.draft
    monkeypatch.setattr(
        chat.proposals, "draft", lambda *a, **k: calls.append(a[1]) or real_draft(*a, **k)
    )
    # Full again only in 10 minutes: round 2's wait (~7 min) doesn't fit this request.
    fake_llm.replies = [with_limits(propose_rent(), "600s"), reply("Proposed your rent.")]
    waiting = ask(ai_user)
    assert isinstance(waiting, chat.Waiting) and not waiting.busy
    pending = PendingTurn.objects.get()
    assert pending.question == QUESTION and pending.conversation is None
    assert "8,000 tokens a minute" in pending.reason
    assert timezone.now() + timedelta(seconds=100) < pending.resume_at
    assert pending.resume_at < timezone.now() + timedelta(seconds=600)
    assert len(fake_llm.calls) == 1 and fake_llm.sleeps == []
    # Nothing is saved as a chat yet, and the question isn't lost.
    assert not Conversation.objects.exists() and not ChatMessage.objects.exists()
    assert not AIProposal.objects.exists()
    state = json.loads(pending.state)
    assert state["rounds"] == 1
    assert [d["tool"] for d in state["drafts"]] == ["add_recurring_expense"]

    cache.clear()  # the minute has passed
    turn = chat.resume(ai_user, pending, TimeBudget(chat.TURN_SECONDS))
    assert isinstance(turn, chat.Turn)
    # One more model call, picking up after the tool's answer; the tool wasn't run again.
    assert len(fake_llm.calls) == 2 and calls == ["add_recurring_expense"]
    sent = fake_llm.calls[1][3].messages
    assert sent[-1]["role"] == "tool"
    assert sent[-2]["tool_calls"][0]["name"] == "add_recurring_expense"
    assert [m["content"] for m in sent if m["role"] == "user"] == [QUESTION]
    assert [m.content for m in turn.conversation.messages.all()] == [
        QUESTION,
        "Proposed your rent.",
    ]
    assert ProposalBundle.objects.count() == 1 and AIProposal.objects.count() == 1
    assert turn.answer.tokens_in == 20 and turn.answer.tools_used == [chat.PROPOSAL_LABEL]
    assert not PendingTurn.objects.exists()


def test_a_turn_in_a_chat_waits_in_that_chat(ai_user, fake_llm):
    conversation = Conversation.objects.create(user=ai_user, title="Rent")
    fake_llm.replies = [with_limits(propose_rent(), "600s"), reply("Done.")]
    ask(ai_user, conversation)
    assert chat.pending_for(ai_user, conversation).question == QUESTION
    assert chat.pending_for(ai_user, None) is None
    with pytest.raises(chat.ValidationError, match="still working on your last question"):
        ask(ai_user, conversation)
    cache.clear()
    turn = chat.resume(ai_user, chat.pending_for(ai_user, conversation), TimeBudget(200))
    assert turn.conversation == conversation and conversation.messages.count() == 2


def test_a_paced_first_call_waits_too(ai_user, fake_llm):
    ratelimits.remember(ai_user, "groq", "openai/gpt-oss-120b", headers("600s"))
    fake_llm.replies = [reply("Hello.")]
    assert isinstance(ask(ai_user), chat.Waiting)
    assert fake_llm.calls == []
    state = json.loads(PendingTurn.objects.get().state)
    assert state["rounds"] == 0 and state["messages"][-1] == {"role": "user", "content": QUESTION}


def test_a_429_after_retries_waits_rather_than_failing(ai_user, fake_llm):
    fake_llm.replies = [ProviderRateLimited(retry_after=150, limits=headers("150s"))]
    assert isinstance(ask(ai_user), chat.Waiting)
    assert len(fake_llm.calls) == 1  # 150s leaves less than a call's 65s of the 200
    assert PendingTurn.objects.get().resume_at > timezone.now() + timedelta(seconds=60)


def test_a_daily_limit_is_still_an_error(ai_user, fake_llm):
    fake_llm.replies = [ProviderRateLimited(retry_after=4 * 3600)]
    with pytest.raises(chat.ChatError, match="rate limit is used up for now. Try again after"):
        ask(ai_user)
    assert not PendingTurn.objects.exists() and not ChatMessage.objects.exists()


def daily_limit():
    return ProviderRateLimited(
        retry_after=4 * 3600, limits=ratelimits.parse_headers({"retry-after": "14400"})
    )


def test_a_daily_limit_mid_turn_carries_on_with_cloudflare(ai_user, fake_llm):
    make_key(ai_user, provider="cloudflare", api_key=CF_TOKEN, account_id=CF_ACCOUNT)
    # Picked on Groq: without a pick the chat would go to Cloudflare first.
    AISettings.objects.filter(user=ai_user).update(task_models={"chat": "groq:openai/gpt-oss-120b"})
    fake_llm.replies = [propose_rent(), daily_limit(), reply("Proposed your rent.")]
    turn = ask(ai_user)
    assert isinstance(turn, chat.Turn) and turn.answer.content == "Proposed your rent."
    assert [c[0] for c in fake_llm.calls] == ["groq", "groq", "cloudflare"]
    # Cloudflare picks up after the tool's answer, with Groq's tool call in the history.
    sent = fake_llm.calls[2][3].messages
    assert sent[-1]["role"] == "tool" and sent[-2]["tool_calls"][0]["id"] == "c1"
    assert AIProposal.objects.count() == 1 and not PendingTurn.objects.exists()


def test_a_kept_turn_resumes_on_cloudflare_after_groqs_daily_limit(ai_user, fake_llm):
    make_key(ai_user, provider="cloudflare", api_key=CF_TOKEN, account_id=CF_ACCOUNT)
    # Picked on Groq: without a pick the chat would go to Cloudflare first.
    AISettings.objects.filter(user=ai_user).update(task_models={"chat": "groq:openai/gpt-oss-120b"})
    fake_llm.replies = [with_limits(propose_rent(), "600s")]
    assert isinstance(ask(ai_user), chat.Waiting)
    cache.clear()
    fake_llm.replies = [daily_limit(), reply("Proposed your rent.")]
    fake_llm.calls.clear()
    turn = chat.resume(ai_user, PendingTurn.objects.get(), TimeBudget(chat.TURN_SECONDS))
    assert isinstance(turn, chat.Turn) and turn.answer.content == "Proposed your rent."
    assert [c[0] for c in fake_llm.calls] == ["groq", "cloudflare"]
    assert AIProposal.objects.count() == 1


def test_waiting_past_the_turns_limit_is_an_error(ai_user, fake_llm):
    fake_llm.replies = [with_limits(propose_rent(), "600s")]
    ask(ai_user)
    pending = PendingTurn.objects.get()
    PendingTurn.objects.filter(pk=pending.pk).update(
        created_at=timezone.now() - timedelta(seconds=chat.MAX_TURN_WAIT - 60)
    )
    # Still held for another ~2.5 minutes: past 15 minutes from the question.
    with pytest.raises(chat.ChatError, match="rate limit is used up") as caught:
        chat.resume(ai_user, pending, TimeBudget(200))
    assert caught.value.question == QUESTION
    assert not PendingTurn.objects.exists() and not ChatMessage.objects.exists()


def test_a_turn_held_by_another_request_isnt_run_twice(ai_user, fake_llm):
    fake_llm.replies = [with_limits(propose_rent(), "600s"), reply("Done.")]
    ask(ai_user)
    pending = PendingTurn.objects.get()
    PendingTurn.objects.filter(pk=pending.pk).update(
        lease_until=timezone.now() + timedelta(seconds=60)
    )
    cache.clear()
    found = chat.resume(ai_user, pending, TimeBudget(200))
    assert isinstance(found, chat.Waiting) and found.busy
    assert len(fake_llm.calls) == 1 and PendingTurn.objects.exists()
    # Once the hold lapses (a request that died), the turn carries on.
    PendingTurn.objects.filter(pk=pending.pk).update(
        lease_until=timezone.now() - timedelta(seconds=1)
    )
    assert isinstance(chat.resume(ai_user, pending, TimeBudget(200)), chat.Turn)


def test_running_out_of_time_after_progress_carries_on_at_once(ai_user, fake_llm, monkeypatch):
    from apps.ai import providers

    fake_llm.replies = [propose_rent(), reply("Done.")]
    now = [0]

    def slow(*args):
        now[0] += 150  # the first round took 150 of the 200 seconds
        return fake_llm.complete(*args)

    monkeypatch.setattr(providers, "adapter_for", lambda provider: slow)
    budget = TimeBudget(chat.TURN_SECONDS, clock=lambda: now[0])
    waiting = chat.ask(ai_user, None, QUESTION, budget, TODAY)
    assert isinstance(waiting, chat.Waiting)
    assert waiting.pending.reason == "" and waiting.pending.resume_at <= timezone.now()
    assert isinstance(chat.resume(ai_user, waiting.pending, TimeBudget(200)), chat.Turn)


def test_a_failure_on_resume_drops_the_turn(ai_user, fake_llm):
    from apps.ai.providers import ProviderError

    fake_llm.replies = [with_limits(propose_rent(), "600s"), ProviderError("http_500")]
    ask(ai_user)
    cache.clear()
    with pytest.raises(chat.ChatError, match="didn't answer") as caught:
        chat.resume(ai_user, PendingTurn.objects.get(), TimeBudget(200))
    assert caught.value.question == QUESTION
    assert not PendingTurn.objects.exists() and not AIProposal.objects.exists()


def test_cancel_gives_the_question_back(ai_user, fake_llm):
    fake_llm.replies = [with_limits(propose_rent(), "600s")]
    ask(ai_user)
    assert chat.cancel(ai_user, PendingTurn.objects.get()) == QUESTION
    assert not PendingTurn.objects.exists() and not AIProposal.objects.exists()


def test_a_draft_whose_category_went_is_left_out(ai_user, fake_llm):
    from apps.transactions.models import Category

    fake_llm.replies = [with_limits(propose_rent(), "600s"), reply("Done.")]
    ask(ai_user)
    Category.objects.filter(user=ai_user, name__iexact="rent").delete()
    cache.clear()
    turn = chat.resume(ai_user, PendingTurn.objects.get(), TimeBudget(200))
    assert turn.answer.content == "Done." and turn.proposals == []


def test_the_page_can_read_a_wait(ai_user, bob):
    chat.wait_notifier(ai_user, "turn-1")(22.6, "Waiting for it to refill.")
    found = chat.current_wait(ai_user, "turn-1")
    assert found["reason"] == "Waiting for it to refill." and 21 <= found["seconds"] <= 23
    assert chat.current_wait(bob, "turn-1") is None
    assert chat.current_wait(ai_user, "turn-2") is None
    chat.wait_notifier(ai_user, "turn-1")(0, "")
    assert chat.current_wait(ai_user, "turn-1") is None


@pytest.mark.parametrize(
    "seconds, words",
    [
        (0, "Any moment now."),
        (-3, "Any moment now."),
        (1, "About 1 second."),
        (22.6, "About 23 seconds."),
        (60, "About 1 minute."),
        (125, "About 2 minutes 5 seconds."),
    ],
)
def test_wait_words(seconds, words):
    assert chat.wait_words(seconds) == words
