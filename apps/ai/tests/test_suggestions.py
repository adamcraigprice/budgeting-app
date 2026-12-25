"""AI suggestions: which rows are queued, what the AI is asked, what comes back and what
accepting does. The provider is a fake that answers from the request (no network)."""

import json
from datetime import date
from decimal import Decimal

import pytest

from apps.ai import cron, providers, suggestions
from apps.ai.models import CallStatus, LLMCallLog, Suggestion, SuggestionStatus
from apps.banking import services as banking
from apps.core import cron as core_cron
from apps.core.audit import Actor
from apps.core.models import AuditEvent
from apps.core.timebudget import TimeBudget
from apps.transactions import services as transactions
from apps.transactions.models import (
    Category,
    CategorySource,
    MerchantAlias,
    MerchantRule,
    RuleSource,
    Transaction,
)

from .conftest import reply

pytestmark = pytest.mark.django_db


def sent_rows(prompt):
    """A suggestion prompt's compact rows as dicts (column name -> value)."""
    return [dict(zip(prompt["columns"], row, strict=True)) for row in prompt.get("rows", [])]


def offered_names(prompt):
    """[{"id", "merchant"}] the prompt asks a tidier name for: the combined call's `rename`
    rows, or the separate names call's [id, merchant] pairs."""
    if "merchants" in prompt:
        return [{"id": i, "merchant": m} for i, m in prompt["merchants"]]
    rename = set(prompt.get("rename", []))
    return [
        {"id": r["id"], "merchant": r["merchant"]} for r in sent_rows(prompt) if r["id"] in rename
    ]


class SmartLLM:
    """Answers each gateway request from its prompt: `categories` maps a merchant (as sent) to
    a category name, `names` maps a merchant to a tidier name (answered for every row, so
    the code must drop names it didn't ask for). `errors` are raised first, in order. Records
    each request's task prompt (parsed JSON) and ProviderRequest."""

    def __init__(self):
        self.categories = {}
        self.names = {}
        self.errors = []
        self.fits = None  # more questions than this and the answer is cut off
        self.prompts = []
        self.requests = []

    def complete(self, provider, api_key, account_id, request):
        if self.errors:
            raise self.errors.pop(0)
        prompt = json.loads(request.messages[-1]["content"])
        self.prompts.append(prompt)
        self.requests.append(request)
        if "rows" in prompt:
            answer = {
                "rows": [
                    {
                        "id": row["id"],
                        "category": self.categories.get(row["merchant"]),
                        "name": self.names.get(row["merchant"]),
                    }
                    for row in sent_rows(prompt)
                ]
            }
        else:
            answer = {
                "names": [
                    {"id": row["id"], "name": self.names.get(row["merchant"])}
                    for row in offered_names(prompt)
                ]
            }
        text = json.dumps(answer)
        if self.fits is not None and len(prompt["rows"]) > self.fits:
            return reply(text[: len(text) // 2], finish_reason="length")
        return reply(text)

    def sent(self, key):
        if key == "merchants":
            return [row for prompt in self.prompts for row in offered_names(prompt)]
        return [row for prompt in self.prompts for row in sent_rows(prompt)]


@pytest.fixture
def llm(monkeypatch):
    from apps.ai import gateway

    fake = SmartLLM()
    monkeypatch.setattr(providers, "adapter_for", lambda provider: fake.complete)
    monkeypatch.setattr(gateway, "_sleep", lambda seconds: None)
    return fake


@pytest.fixture
def account(alice):
    return banking.create_account(Actor.for_user(alice), user=alice, name="Card", type="chequing")


def saved(account, merchant, amount="-20.00", raw="", **fields):
    return transactions.create_transaction(
        Actor.for_user(account.user),
        account=account,
        merchant_name=merchant,
        amount=Decimal(amount),
        date=date(2026, 10, 1),
        raw_description=raw,
        **fields,
    )


def category(user, name):
    return Category.objects.get(user=user, name=name)


def run(user, seconds=60, **kwargs):
    return suggestions.run(user, TimeBudget(seconds), **kwargs)


# --- The queue ---


def test_an_uncategorized_row_gets_a_pending_suggestion_and_stays_as_it_is(ai_user, account, llm):
    row = saved(account, "Amzn Mktp Ca")
    llm.categories["Amzn Mktp Ca"] = "Shopping"
    llm.names["Amzn Mktp Ca"] = "Amazon"
    result = run(ai_user)
    assert (result.checked, result.suggested, result.error) == (1, 1, "")
    suggestion = Suggestion.objects.get(transaction=row)
    assert suggestion.status == SuggestionStatus.PENDING
    assert suggestion.category == category(ai_user, "Shopping")
    assert suggestion.merchant_name == "Amazon"
    row.refresh_from_db()
    assert (row.category, row.merchant_name) == (None, "Amzn Mktp Ca")
    assert list(suggestions.pending(ai_user)) == [suggestion]


def test_the_ai_sees_only_the_allowed_fields(ai_user, account, llm):
    saved(account, "Grounds Cafe", raw="SQ *GROUNDS CAFE", notes="with Jordan")
    run(ai_user)
    (sent,) = llm.sent("transactions")
    assert sent == {
        "id": 0,
        "date": "2026-10-01",
        "merchant": "Grounds Cafe",
        "amount": "-20.00",
        "currency": "CAD",
        "category": None,
    }
    assert llm.sent("merchants") == [{"id": 0, "merchant": "Grounds Cafe"}]
    categories = llm.prompts[0]["categories"]
    assert set(categories) == {"expense", "income"}
    assert "Dining" in categories["expense"] and "Pay" in categories["income"]
    assert "Transfer" not in json.dumps(categories)


def test_one_call_per_batch_with_low_reasoning_and_output_sized_to_it(ai_user, account, llm):
    for merchant in ("Amzn Mktp Ca", "Wdgt Wrld Mkt", "Grounds Cafe"):
        saved(account, merchant)
    run(ai_user)
    (request,) = llm.requests
    assert request.model == "openai/gpt-oss-120b"
    assert request.reasoning_effort == "low"
    assert request.max_tokens == suggestions.OUTPUT_BASE + 3 * suggestions.OUTPUT_PER_ROW
    assert request.max_tokens < 2000
    # Compact JSON: no spaces after separators.
    assert ", " not in request.messages[-1]["content"]


def test_a_separate_names_model_gets_its_own_call(ai_user, account, llm):
    from apps.ai.models import AISettings

    AISettings.objects.filter(user=ai_user).update(
        task_models={"merchant_names": "groq:openai/gpt-oss-20b"}
    )
    row = saved(account, "Amzn Mktp Ca")
    llm.categories["Amzn Mktp Ca"] = "Shopping"
    llm.names["Amzn Mktp Ca"] = "Amazon"
    run(ai_user)
    first, second = llm.requests
    assert llm.prompts[0]["rename"] == []
    assert (first.model, second.model) == ("openai/gpt-oss-120b", "openai/gpt-oss-20b")
    assert llm.prompts[1]["merchants"] == [[0, "Amzn Mktp Ca"]]
    suggestion = Suggestion.objects.get(transaction=row)
    assert (suggestion.category.name, suggestion.merchant_name) == ("Shopping", "Amazon")


def test_settled_rows_are_never_queued(ai_user, account, llm):
    dining = category(ai_user, "Dining")
    saved(account, "Mine", category=dining)  # the user's pick
    learned = saved(account, "Learned")
    Transaction.objects.filter(pk=learned.pk).update(
        category=dining, category_source=CategorySource.LEARNED, confidence=Decimal("0.60")
    )
    sure = saved(account, "Plaid sure")
    Transaction.objects.filter(pk=sure.pk).update(
        category=dining, category_source=CategorySource.PLAID, confidence=Decimal("0.85")
    )
    unsure = saved(account, "Plaid unsure")
    Transaction.objects.filter(pk=unsure.pk).update(
        category=dining, category_source=CategorySource.PLAID, confidence=Decimal("0.50")
    )
    rule = saved(account, "Some Cafe")
    Transaction.objects.filter(pk=rule.pk).update(
        category=dining, category_source=CategorySource.RULE, confidence=Decimal("0.70")
    )
    assert set(suggestions.queued_transactions(ai_user)) == {unsure, rule}


def test_transfer_halves_are_never_queued(ai_user, account, llm):
    other = banking.create_account(
        Actor.for_user(ai_user), user=ai_user, name="Savings", type="savings"
    )
    out = saved(account, "Transfer out", amount="-50")
    back = saved(other, "Transfer in", amount="50")
    transactions.mark_transfer(Actor.for_user(ai_user), out, back)
    assert list(suggestions.queued_transactions(ai_user)) == []


def test_a_rule_taught_since_settles_the_row_without_asking(ai_user, account, llm):
    row = saved(account, "Corner Store")
    MerchantRule.objects.create(
        user=ai_user, merchant_key="corner store", category=category(ai_user, "Groceries")
    )
    result = run(ai_user)
    assert llm.prompts == []
    assert result.checked == 1 and result.suggested == 0
    assert Suggestion.objects.get(transaction=row).status == SuggestionStatus.EMPTY


def test_a_row_the_scanner_would_block_is_left_out_not_the_batch(ai_user, account, llm):
    typed = saved(account, "Spotify P1A 2B3")  # a postal code's shape, typed by hand
    shop = saved(account, "Wdgt Wrld Mkt")
    llm.categories["Wdgt Wrld Mkt"] = "Shopping"
    result = run(ai_user)
    assert result.suggested == 1
    assert [row["merchant"] for row in llm.sent("transactions")] == ["Wdgt Wrld Mkt"]
    assert Suggestion.objects.get(transaction=typed).status == SuggestionStatus.EMPTY
    assert Suggestion.objects.get(transaction=shop).status == SuggestionStatus.PENDING
    assert not LLMCallLog.objects.filter(user=ai_user, status=CallStatus.BLOCKED).exists()


def test_nothing_useful_is_kept_as_empty_and_not_asked_again(ai_user, account, llm):
    row = saved(account, "Zzz Unknown")
    run(ai_user)
    assert Suggestion.objects.get(transaction=row).status == SuggestionStatus.EMPTY
    calls = len(llm.prompts)
    run(ai_user)
    assert len(llm.prompts) == calls
    assert list(suggestions.pending(ai_user)) == []


def test_ai_off_sends_nothing(alice, account, llm):
    saved(account, "Amzn Mktp Ca")
    assert run(alice) == suggestions.RunResult()
    assert llm.prompts == []


def test_rows_go_in_batches(ai_user, account, llm, monkeypatch):
    monkeypatch.setattr(suggestions, "BATCH_SIZE", 2)
    for index in range(5):
        saved(account, f"Shop {chr(65 + index)}")
    result = run(ai_user)
    assert result.checked == 5
    assert [len(p["rows"]) for p in llm.prompts] == [2, 2, 1]


def test_an_answer_cut_off_is_asked_for_again_in_smaller_batches(ai_user, account, llm):
    """Rows whose answer didn't fit counted as looked at, for good (ISSUE-903)."""
    rows = [saved(account, f"Shop {chr(65 + index)}") for index in range(6)]
    llm.categories = {row.merchant_name: "Shopping" for row in rows}
    llm.fits = 3
    result = run(ai_user)
    assert [len(p["rows"]) for p in llm.prompts] == [6, 3, 3]
    assert (result.checked, result.suggested, result.error) == (6, 6, "")
    assert list(LLMCallLog.objects.order_by("created_at").values_list("status", "error")) == [
        (CallStatus.ERROR, "cut_off"),
        (CallStatus.OK, ""),
        (CallStatus.OK, ""),
    ]


def test_an_answer_cut_off_even_for_one_row_keeps_the_others_queued(ai_user, account, llm):
    for index in range(4):
        saved(account, f"Shop {chr(65 + index)}")
    llm.fits = 0
    result = run(ai_user)
    assert [len(p["rows"]) for p in llm.prompts] == [4, 2, 1]
    assert (result.checked, result.remaining) == (1, True)
    assert "ran out of room" in result.error
    assert suggestions.queued_count(ai_user) == 3
    llm.fits = None
    assert run(ai_user).checked == 3


def test_a_merchant_is_asked_about_once_for_all_its_rows(ai_user, account, llm):
    coffee = [saved(account, "Tim Hortons", amount=f"-{2 + i}.10") for i in range(6)]
    saved(account, "Loblaws")
    llm.categories.update({"Tim Hortons": "Dining", "Loblaws": "Groceries"})
    llm.names["Tim Hortons"] = "Tim Hortons Coffee"
    result = run(ai_user)
    # Same-date rows are queued by primary key (a random UUID), so the order isn't fixed.
    assert sorted(row["merchant"] for row in llm.sent("transactions")) == [
        "Loblaws",
        "Tim Hortons",
    ]
    assert len(llm.prompts) == 1
    assert (result.checked, result.suggested) == (7, 7)
    for row in coffee:
        suggestion = Suggestion.objects.get(transaction=row)
        assert suggestion.category == category(ai_user, "Dining")
        assert suggestion.merchant_name == "Tim Hortons Coffee"
        assert suggestion.status == SuggestionStatus.PENDING


def test_money_in_and_out_from_one_merchant_are_asked_apart(ai_user, account, llm):
    saved(account, "Costco", amount="-80.00")
    refund = saved(account, "Costco", amount="25.00")
    llm.categories["Costco"] = "Groceries"
    run(ai_user)
    assert sorted(row["amount"] for row in llm.sent("transactions")) == ["-80.00", "25.00"]
    assert Suggestion.objects.get(transaction=refund).category == category(ai_user, "Groceries")


def test_person_to_person_rows_are_never_grouped(ai_user, account, llm):
    for name in ("JANE EXAMPLE", "JOHN SAMPLE"):
        saved(account, "E-transfer (sent)", raw=f"INTERAC E-TRANSFER SENT {name}")
    for handle in ("JQUINLAN", "MSMITH"):
        saved(account, handle.title(), raw=f"PAYPAL *{handle}")
    run(ai_user)
    assert len(llm.sent("transactions")) == 4


def test_a_short_budget_leaves_rows_queued(ai_user, account, llm):
    saved(account, "Amzn Mktp Ca")
    result = run(ai_user, seconds=suggestions.MIN_SECONDS_FOR_A_BATCH - 1)
    assert (result.checked, result.remaining) == (0, True)
    assert llm.prompts == []


def test_a_rate_limit_stops_and_the_rows_are_retried_next_time(ai_user, account, llm):
    row = saved(account, "Amzn Mktp Ca")
    llm.categories["Amzn Mktp Ca"] = "Shopping"
    llm.errors = [providers.RateLimited(retry_after=60)]
    result = run(ai_user)
    assert result.retry and result.remaining and result.rate_limited
    assert result.provider_label == "Groq" and result.resets_at is not None
    assert "Groq's rate limit is used up" in result.error
    assert not Suggestion.objects.filter(transaction=row).exists()
    assert LLMCallLog.objects.get(user=ai_user).status == CallStatus.RATE_LIMITED
    result = run(ai_user)
    assert result.error == "" and result.suggested == 1
    assert Suggestion.objects.get(transaction=row).category == category(ai_user, "Shopping")


def test_a_rate_limit_on_the_names_call_keeps_the_whole_batch_queued(ai_user, account, llm):
    from apps.ai.models import AISettings

    AISettings.objects.filter(user=ai_user).update(
        task_models={"merchant_names": "groq:openai/gpt-oss-20b"}
    )
    row = saved(account, "Amzn Mktp Ca")
    llm.categories["Amzn Mktp Ca"] = "Shopping"
    original = llm.complete

    def categorize_then_429(provider, api_key, account_id, request):
        if "merchants" in request.messages[-1]["content"]:
            raise providers.RateLimited(retry_after=60)
        return original(provider, api_key, account_id, request)

    llm.complete = categorize_then_429
    assert run(ai_user).retry
    assert not Suggestion.objects.filter(transaction=row).exists()


def test_an_answer_out_of_shape_marks_the_rows_looked_at(ai_user, account, monkeypatch):
    from apps.ai import gateway

    monkeypatch.setattr(providers, "adapter_for", lambda p: lambda *a: reply('{"ok": true}'))
    monkeypatch.setattr(gateway, "_sleep", lambda seconds: None)
    row = saved(account, "Amzn Mktp Ca")
    result = run(ai_user)
    assert (result.checked, result.error) == (1, "")
    assert Suggestion.objects.get(transaction=row).status == SuggestionStatus.EMPTY


def test_a_key_problem_stops_with_its_message(ai_user, account, llm):
    saved(account, "Amzn Mktp Ca")
    llm.errors = [providers.KeyRejected("key_rejected")]
    result = run(ai_user)
    assert "refused your key" in result.error and not result.retry


def test_answers_that_dont_fit_are_dropped(ai_user, account, llm):
    shop = saved(account, "Some Shop")
    pay = saved(account, "Acme", amount="-10")
    same = saved(account, "Pizza Place", category=category(ai_user, "Dining"))
    Transaction.objects.filter(pk=same.pk).update(
        category_source=CategorySource.RULE, confidence=Decimal("0.70")
    )
    llm.categories.update({"Some Shop": "Made Up", "Acme": "Pay", "Pizza Place": "Dining"})
    llm.names.update({"Some Shop": "Call 416-555-0199", "Acme": "ACME", "Pizza Place": "x" * 61})
    result = run(ai_user)
    assert result.suggested == 0
    assert {s.transaction for s in Suggestion.objects.all()} == {shop, pay, same}
    assert set(Suggestion.objects.values_list("status", flat=True)) == {SuggestionStatus.EMPTY}


@pytest.mark.parametrize(
    ("name", "kept"),
    [
        ("Amazon", "Amazon"),
        ("  Amazon  Marketplace ", "Amazon Marketplace"),
        ("amzn mktp ca", ""),
        ("Amazon 4111 1111 1111 1111", ""),
        ("jordan@example.com", ""),
        ("Shop 1234567", ""),
        ("", ""),
        (None, ""),
    ],
)
def test_tidy_name(name, kept):
    assert suggestions.tidy_name(name, "Amzn Mktp Ca") == kept


def test_processor_rows_send_only_the_processor_and_get_no_name(ai_user, account, llm):
    paypal = saved(account, "Jquinlan", raw="PAYPAL *JQUINLAN")
    saved(account, "Pizza Nova", raw="TST-PIZZA NOVA 1234 TOR")
    saved(account, "E-transfer (sent)", raw="INTERAC E-TRANSFER SENT JANE EXAMPLE")
    llm.categories["PayPal"] = "Shopping"
    llm.names["PayPal"] = "Jquinlan's Shop"
    run(ai_user)
    assert {row["merchant"] for row in llm.sent("transactions")} == {
        "PayPal",
        "Pizza Nova",
        "E-transfer (sent)",
    }
    assert [row["merchant"] for row in llm.sent("merchants")] == ["Pizza Nova"]
    suggestion = Suggestion.objects.get(transaction=paypal)
    assert (suggestion.category.name, suggestion.merchant_name) == ("Shopping", "")
    assert "quinlan" not in json.dumps(llm.prompts).casefold()


# --- Transfers between the user's own accounts ---


def test_money_moved_between_own_accounts_isnt_asked_about(ai_user, account, llm):
    other = banking.create_account(Actor.for_user(ai_user), name="CIBC", type="chequing")
    out = saved(account, "E-transfer (sent)", amount="-500.00")
    into = saved(other, "E-transfer (received)", amount="500.00")
    run(ai_user)
    assert llm.sent("transactions") == []
    transactions.dismiss_transfer(Actor.for_user(ai_user), out, into)
    run(ai_user)
    assert len(llm.sent("transactions")) == 2


def test_a_waiting_suggestion_hides_while_the_row_may_be_a_transfer(ai_user, account, llm):
    out = saved(account, "Mystery", amount="-500.00")
    llm.categories["Mystery"] = "Shopping"
    run(ai_user)
    assert suggestions.pending_count(ai_user) == suggestions.pending(ai_user).count() == 1
    other = banking.create_account(Actor.for_user(ai_user), name="CIBC", type="chequing")
    into = saved(other, "Deposit", amount="500.00")
    assert suggestions.pending_count(ai_user) == suggestions.pending(ai_user).count() == 0
    transactions.dismiss_transfer(Actor.for_user(ai_user), out, into)
    assert suggestions.pending_count(ai_user) == suggestions.pending(ai_user).count() == 1


def test_an_e_transfer_from_nobody_named_is_never_called_pay(ai_user, account, llm):
    received = saved(account, "E-transfer (received)", amount="500.00")
    deposit = saved(account, "Direct Dep", amount="900.00")
    llm.categories |= {"E-transfer (received)": "Pay", "Direct Dep": "Pay"}
    run(ai_user)
    assert Suggestion.objects.get(transaction=received).status == SuggestionStatus.EMPTY
    assert Suggestion.objects.get(transaction=deposit).category == category(ai_user, "Pay")


def test_accepting_one_e_transfers_category_teaches_nothing_about_the_rest(ai_user, account, llm):
    row = saved(account, "E-transfer (sent)", amount="-900.00")
    llm.categories["E-transfer (sent)"] = "Rent"
    run(ai_user)
    suggestions.accept(Actor.for_user(ai_user), Suggestion.objects.get(transaction=row))
    row.refresh_from_db()
    assert row.category == category(ai_user, "Rent")
    assert not MerchantRule.objects.exists()


# --- Accepting and dismissing ---


def pending_suggestion(ai_user, account, llm, merchant="Amzn Mktp Ca", amount="-20.00"):
    row = saved(account, merchant, amount=amount)
    llm.categories[merchant] = "Shopping"
    llm.names[merchant] = "Amazon"
    run(ai_user)
    return row, Suggestion.objects.get(transaction=row)


def test_accepting_applies_the_name_category_alias_and_an_ai_rule(ai_user, account, llm):
    row, suggestion = pending_suggestion(ai_user, account, llm)
    suggestions.accept(Actor.for_user(ai_user), suggestion)
    row.refresh_from_db()
    shopping = category(ai_user, "Shopping")
    assert (row.merchant_name, row.category, row.category_source) == (
        "Amazon",
        shopping,
        CategorySource.AI,
    )
    alias = MerchantAlias.objects.get(user=ai_user)
    assert (alias.merchant_key, alias.name) == ("amzn mktp ca", "Amazon")
    rule = MerchantRule.objects.get(user=ai_user)
    assert (rule.merchant_key, rule.category, rule.source) == ("amazon", shopping, RuleSource.AI)
    suggestion.refresh_from_db()
    assert suggestion.status == SuggestionStatus.ACCEPTED
    changed = AuditEvent.objects.filter(
        user=ai_user, object_type="transactions.transaction", action="update"
    )
    assert changed.exists()


def test_accepting_never_replaces_the_users_rule(ai_user, account, llm):
    row, suggestion = pending_suggestion(ai_user, account, llm, merchant="Corner")
    suggestion.merchant_name = ""
    suggestion.save()
    groceries = category(ai_user, "Groceries")
    MerchantRule.objects.create(user=ai_user, merchant_key="corner", category=groceries)
    suggestions.accept(Actor.for_user(ai_user), suggestion)
    rule = MerchantRule.objects.get(user=ai_user)
    assert (rule.category, rule.source) == (groceries, RuleSource.LEARNED)
    row.refresh_from_db()
    assert row.category == category(ai_user, "Shopping")  # the row the user accepted it for


def test_a_category_the_user_picked_since_stays(ai_user, account, llm):
    row, suggestion = pending_suggestion(ai_user, account, llm)
    dining = category(ai_user, "Dining")
    transactions.recategorize(Actor.for_user(ai_user), row, dining)
    assert list(suggestions.pending(ai_user)) == []  # no longer worth showing
    suggestions.accept(Actor.for_user(ai_user), suggestion)
    row.refresh_from_db()
    assert row.category == dining


def test_accepting_twice_is_refused(ai_user, account, llm):
    _, suggestion = pending_suggestion(ai_user, account, llm)
    suggestions.accept(Actor.for_user(ai_user), suggestion)
    with pytest.raises(Exception, match="already handled"):
        suggestions.accept(Actor.for_user(ai_user), suggestion)


def test_another_user_cannot_accept(ai_user, account, llm, bob):
    _, suggestion = pending_suggestion(ai_user, account, llm)
    with pytest.raises(Exception, match="another user"):
        suggestions.accept(Actor.for_user(bob), suggestion)


def test_dismissing_keeps_the_row_and_never_asks_again(ai_user, account, llm):
    row, suggestion = pending_suggestion(ai_user, account, llm)
    suggestions.dismiss(Actor.for_user(ai_user), suggestion)
    row.refresh_from_db()
    assert (row.category, row.merchant_name) == (None, "Amzn Mktp Ca")
    assert list(suggestions.queued_transactions(ai_user)) == []


def test_accept_all(ai_user, account, llm):
    pending_suggestion(ai_user, account, llm, merchant="Amzn Mktp Ca")
    pending_suggestion(ai_user, account, llm, merchant="Best Buy Ca")
    assert suggestions.accept_all(Actor.for_user(ai_user), ai_user) == 2
    assert not Transaction.objects.filter(user=ai_user, category=None).exists()


def test_an_accepted_name_renames_later_imports_and_syncs(ai_user, account, llm):
    _, suggestion = pending_suggestion(ai_user, account, llm)
    suggestions.accept(Actor.for_user(ai_user), suggestion)
    from apps.transactions.aliases import AliasBook

    book = AliasBook(ai_user)
    assert book.merchant("AMZN MKTP CA") == "Amazon"
    assert book.merchant("Pizza Nova") == "Pizza Nova"


# --- The daily cron ---


def test_the_cron_job_is_registered_and_not_atomic():
    job = core_cron.jobs()["ai_suggestions"]
    assert job is cron.ai_suggestions and job.cron_atomic is False


def test_the_cron_job_works_through_the_queue(ai_user, account, llm):
    row = saved(account, "Amzn Mktp Ca")
    llm.categories["Amzn Mktp Ca"] = "Shopping"
    result = core_cron.run_daily(TimeBudget(200), {"ai_suggestions": cron.ai_suggestions})
    assert result.failures == []
    assert Suggestion.objects.get(transaction=row).status == SuggestionStatus.PENDING
