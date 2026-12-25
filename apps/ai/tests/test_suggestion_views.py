"""AI suggestions in the app: on the import review (applied only by confirming with them) and
on the suggestions page for saved rows (accept, dismiss, accept all), plus the htmx runs."""

import pytest
from django.urls import reverse

from apps.ai import suggestions
from apps.ai.models import Suggestion, SuggestionStatus
from apps.banking import services as banking
from apps.core.audit import Actor
from apps.core.timebudget import TimeBudget
from apps.imports import services as imports
from apps.imports.models import ImportRow
from apps.transactions.models import (
    Category,
    CategorySource,
    MerchantAlias,
    MerchantRule,
    RuleSource,
    Transaction,
)

from .test_suggestions import llm, saved  # noqa: F401  (llm is a fixture)

pytestmark = pytest.mark.django_db

HEADER = (
    "Following data is valid as of 20261015093000 (Year/Month/Day/Hour/Minute/Second)\n\n\n"
    "First Bank Card,Transaction Type,Date Posted, Transaction Amount,Description\n\n\n"
)


def bmo(*lines):
    rows = [
        f"'5000111122223333',DEBIT,2026100{day},{amount},{text}"
        for day, (amount, text) in enumerate(lines, start=1)
    ]
    return (HEADER + "\n".join(rows) + "\n").encode()


STATEMENT = bmo(
    ("-45.67", "[DN]WDGT WRLD MKT"), ("-4.50", "[DN]SOME CAFE"), ("-9.99", "PAYPAL *JQUINLAN")
)


def category(user, name):
    return Category.objects.get(user=user, name=name)


@pytest.fixture
def account(alice):
    return banking.create_account(
        Actor.for_user(alice), user=alice, name="Chequing", type="chequing"
    )


@pytest.fixture
def review(ai_user, account, llm):  # noqa: F811
    """A statement waiting for review that the AI has looked at."""
    batch = imports.create_batch(Actor.for_user(ai_user), account, STATEMENT)
    llm.categories.update({"Wdgt Wrld Mkt": "Shopping", "Some Cafe": "Entertainment"})
    llm.names.update({"Wdgt Wrld Mkt": "Widget World"})
    suggestions.run(ai_user, TimeBudget(60), group=batch.group, saved=False)
    return batch.group


def rows(group):
    return {row.merchant_name: row for row in ImportRow.objects.filter(batch__group=group)}


def confirm_data(group, **overrides):
    """What the review form posts as rendered: every row ticked, the shown category, ticked
    renames."""
    data = {}
    for row in ImportRow.objects.filter(batch__group=group):
        data[f"include_{row.pk}"] = "on"
        data[f"category_{row.pk}"] = str(row.ai_category_id or row.category_id or "")
        if row.ai_merchant_name:
            data[f"rename_{row.pk}"] = "on"
    data.update(overrides)
    return data


def test_the_review_rows_hold_the_suggestion_beside_the_rule(review):
    found = rows(review)
    widget, cafe, paypal = found["Wdgt Wrld Mkt"], found["Some Cafe"], found["Jquinlan"]
    assert widget.category is None and widget.ai_category.name == "Shopping"
    assert widget.ai_merchant_name == "Widget World"
    # The built-in rule's guess stays; the AI's sits beside it.
    assert (cafe.category.name, cafe.category_source) == ("Dining", CategorySource.RULE)
    assert cafe.ai_category.name == "Entertainment"
    assert paypal.ai_checked and paypal.ai_merchant_name == ""
    assert all(row.ai_checked for row in found.values())


@pytest.mark.parametrize("pressed", ["import", "discard"])
def test_an_answer_that_arrives_after_the_import_isnt_lost(
    ai_user,
    account,
    llm,  # noqa: F811
    monkeypatch,
    pressed,
):
    """It was an error in the log, and the same rows were asked (and paid for) again."""
    actor = Actor.for_user(ai_user)
    batch = imports.create_batch(actor, account, STATEMENT)
    llm.categories.update({"Wdgt Wrld Mkt": "Shopping"})
    llm.names.update({"Wdgt Wrld Mkt": "Widget World"})
    answer = suggestions._suggest

    def meanwhile(*args):
        found = answer(*args)
        if pressed == "import":
            imports.confirm_batch(actor, batch)
        else:
            imports.discard_batch(actor, batch)
        return found

    monkeypatch.setattr(suggestions, "_suggest", meanwhile)
    result = suggestions.run(ai_user, TimeBudget(60), group=batch.group, saved=False)
    assert not result.error
    if pressed == "discard":
        assert not Transaction.objects.for_user(ai_user).exists()
        return
    widget = Transaction.objects.get(user=ai_user, merchant_name="Wdgt Wrld Mkt")
    assert widget.ai_suggestion.category.name == "Shopping"
    assert widget.ai_suggestion.merchant_name == "Widget World"
    assert not suggestions.queued_transactions(ai_user).exists()


def test_the_review_page_starts_on_the_ai_pick_and_offers_the_name(client, review):
    client.force_login(review.user)
    page = client.get(review.get_absolute_url()).content.decode()
    widget = rows(review)["Wdgt Wrld Mkt"]
    shopping = category(review.user, "Shopping")
    assert f'<option value="{shopping.pk}" selected>' in page
    assert f'name="rename_{widget.pk}"' in page and "Rename to Widget World" in page
    assert "suggested Shopping" in page
    assert reverse("ai_suggestion_run") not in page  # nothing left to ask about


def test_the_review_page_asks_the_ai_on_load(client, ai_user, account, llm):  # noqa: F811
    batch = imports.create_batch(Actor.for_user(ai_user), account, STATEMENT)
    client.force_login(ai_user)
    page = client.get(batch.group.get_absolute_url()).content.decode()
    assert reverse("ai_suggestion_run") in page and str(batch.group.pk) in page
    assert llm.prompts == []  # the page itself never waits on the AI


def test_confirming_with_the_suggestions_accepts_them(client, review):
    client.force_login(review.user)
    response = client.post(review.get_absolute_url(), confirm_data(review))
    assert response.status_code == 302
    user = review.user
    widget = Transaction.objects.get(user=user, merchant_name="Widget World")
    assert (widget.category.name, widget.category_source) == ("Shopping", CategorySource.AI)
    alias = MerchantAlias.objects.get(user=user)
    assert (alias.merchant_key, alias.name) == ("wdgt wrld mkt", "Widget World")
    rule = MerchantRule.objects.get(user=user, merchant_key="widget world")
    assert rule.source == RuleSource.AI
    cafe = Transaction.objects.get(user=user, merchant_name="Some Cafe")
    assert cafe.category_source == CategorySource.AI


def test_unticking_the_name_or_picking_the_rule_keeps_them(client, review):
    found = rows(review)
    widget, cafe = found["Wdgt Wrld Mkt"], found["Some Cafe"]
    data = confirm_data(review, **{f"category_{cafe.pk}": str(cafe.category_id)})
    del data[f"rename_{widget.pk}"]
    client.force_login(review.user)
    client.post(review.get_absolute_url(), data)
    user = review.user
    assert Transaction.objects.filter(user=user, merchant_name="Wdgt Wrld Mkt").exists()
    assert not MerchantAlias.objects.filter(user=user).exists()
    cafe = Transaction.objects.get(user=user, merchant_name="Some Cafe")
    assert (cafe.category.name, cafe.category_source) == ("Dining", CategorySource.RULE)


def test_a_review_posted_before_the_ai_answered_keeps_the_rules(review):
    """The confirm service never applies an AI pick on its own."""
    imports.confirm_group(Actor.for_user(review.user), review)
    cafe = Transaction.objects.get(user=review.user, merchant_name="Some Cafe")
    assert cafe.category_source == CategorySource.RULE
    assert Transaction.objects.filter(user=review.user, merchant_name="Wdgt Wrld Mkt").exists()


def test_the_next_import_takes_the_accepted_name_and_rule(client, review, account, llm):  # noqa: F811
    client.force_login(review.user)
    client.post(review.get_absolute_url(), confirm_data(review))
    batch = imports.create_batch(
        Actor.for_user(review.user), account, bmo(("-12.00", "[DN]WDGT WRLD MKT"))
    )
    row = batch.rows.get()
    assert (row.merchant_name, row.category.name, row.category_source) == (
        "Widget World",
        "Shopping",
        CategorySource.LEARNED,
    )
    assert list(suggestions.queued_import_rows(review.user, batch.group)) == []


# --- The htmx run ---


def test_run_answers_a_notice_for_a_review(client, ai_user, account, llm):  # noqa: F811
    batch = imports.create_batch(Actor.for_user(ai_user), account, STATEMENT)
    llm.categories["Wdgt Wrld Mkt"] = "Shopping"
    client.force_login(ai_user)
    response = client.post(reverse("ai_suggestion_run"), {"group": str(batch.group.pk)})
    page = response.content.decode()
    assert "The AI suggested something for 1 row, marked AI below" in page
    assert "efresh" not in page  # that would undo what was picked on the review meanwhile
    url = f"{batch.group.get_absolute_url()}?suggested"
    assert f'data-suggested="{url}"' in page
    # imports.js puts these rows on the page: only the ones the AI has something for.
    found = client.get(url).content.decode()
    assert found.count('<tr data-merchant="wdgt wrld mkt"') == found.count("<tr") == 1
    assert "suggested Shopping" in found and "<html" not in found
    assert not Transaction.objects.filter(user=ai_user).exists()


def test_another_users_suggested_rows_are_a_404(client, review, bob):
    client.force_login(bob)
    assert client.get(f"{review.get_absolute_url()}?suggested").status_code == 404


def test_run_for_saved_rows_links_to_the_suggestions(client, ai_user, account, llm):  # noqa: F811
    saved(account, "Wdgt Wrld Mkt")
    llm.categories["Wdgt Wrld Mkt"] = "Shopping"
    client.force_login(ai_user)
    page = client.post(reverse("ai_suggestion_run")).content.decode()
    assert "1 transaction" in page and reverse("ai_suggestions") in page


class OneBatchBudget:
    """Time for one batch, then none."""

    def __init__(self, seconds):
        self.calls = 0

    def remaining(self):
        self.calls += 1
        return 100 if self.calls == 1 else 0


def test_run_continues_while_rows_remain(client, ai_user, account, llm, monkeypatch):  # noqa: F811
    from apps.ai import views

    monkeypatch.setattr(suggestions, "BATCH_SIZE", 1)
    monkeypatch.setattr(views, "TimeBudget", OneBatchBudget)
    saved(account, "Shop A")
    saved(account, "Shop B")
    client.force_login(ai_user)
    page = client.post(reverse("ai_suggestion_run")).content.decode()
    assert 'hx-trigger="load"' in page and "Still asking" in page
    assert '<progress max="2" value="1" aria-hidden="true">' in page and "1 of 2 rows done." in page
    assert Suggestion.objects.filter(transaction__user=ai_user).count() == 1


def test_run_shows_a_rate_limit_with_progress_and_resumes_after_the_reset(
    client,
    ai_user,
    account,
    llm,  # noqa: F811
    monkeypatch,
):
    from apps.ai import providers

    monkeypatch.setattr(suggestions, "BATCH_SIZE", 1)
    for merchant in ("Shop A", "Shop B", "Shop C"):
        saved(account, merchant)
    # The first batch goes through, then Groq says to wait 30 seconds.
    original = llm.complete

    def complete(*args):
        if llm.prompts:
            raise providers.RateLimited(retry_after=30)
        return original(*args)

    llm.complete = complete
    client.force_login(ai_user)
    page = client.post(reverse("ai_suggestion_run"), {"done": "4"}).content.decode()
    assert (
        "Groq&#x27;s rate limit is used up for this minute. 5 of 7 rows done; carrying on at"
        in page
    )
    assert '<progress max="7" value="5" aria-hidden="true">' in page
    assert 'hx-trigger="load delay:31s"' in page
    assert '"done": "5"' in page
    assert "Still asking" not in page


def test_a_provider_outage_tries_again_in_a_minute(client, ai_user, account, llm):  # noqa: F811
    from apps.ai import providers

    saved(account, "Wdgt Wrld Mkt")
    llm.errors = [providers.Unreachable()]
    client.force_login(ai_user)
    page = client.post(reverse("ai_suggestion_run"), {"done": "nonsense"}).content.decode()
    assert "didn" in page and "stay queued; trying again at" in page
    assert 'hx-trigger="load delay:61s"' in page
    assert '<progress max="1" value="0" aria-hidden="true">' in page


def test_a_key_problem_doesnt_poll(client, ai_user, account, llm):  # noqa: F811
    from apps.ai import providers

    saved(account, "Wdgt Wrld Mkt")
    llm.errors = [providers.KeyRejected()]
    client.force_login(ai_user)
    page = client.post(reverse("ai_suggestion_run")).content.decode()
    assert "refused your key" in page and "hx-trigger" not in page


def test_run_refuses_another_users_review(client, alice, bob, account):
    batch = imports.create_batch(Actor.for_user(alice), account, STATEMENT)
    client.force_login(bob)
    response = client.post(reverse("ai_suggestion_run"), {"group": str(batch.group.pk)})
    assert response.status_code == 404
    response = client.post(reverse("ai_suggestion_run"), {"group": "not-a-uuid"})
    assert response.status_code == 404


def test_run_with_ai_off_says_nothing(client, alice, account):
    saved(account, "Wdgt Wrld Mkt")
    client.force_login(alice)
    assert client.post(reverse("ai_suggestion_run")).content.decode().strip() == ""


# --- The suggestions page ---


@pytest.fixture
def pending(ai_user, account, llm):  # noqa: F811
    row = saved(account, "Wdgt Wrld Mkt")
    llm.categories["Wdgt Wrld Mkt"] = "Shopping"
    llm.names["Wdgt Wrld Mkt"] = "Widget World"
    suggestions.run(ai_user, TimeBudget(60))
    return Suggestion.objects.get(transaction=row)


def test_the_page_lists_pending_suggestions_only_for_the_user(client, pending, bob):
    client.force_login(pending.user)
    page = client.get(reverse("ai_suggestions")).content.decode()
    assert "Wdgt Wrld Mkt" in page and "Shopping" in page and "Rename to Widget World" in page
    assert reverse("ai_suggestion_accept", args=[pending.pk]) in page
    client.force_login(bob)
    page = client.get(reverse("ai_suggestions")).content.decode()
    # Bob has AI off and nothing waiting: the page says what it is and where to turn AI on
    assert "Wdgt Wrld Mkt" not in page and "No suggestions waiting" not in page
    assert "AI is off, so nothing new is suggested." in page
    assert f'href="{reverse("ai_settings")}">Open AI settings</a>' in page


def test_the_page_is_the_suggestions_tab_with_one_empty_state(client, ai_user):
    client.force_login(ai_user)
    page = client.get(reverse("ai_suggestions")).content.decode()
    assert "<h1>Suggestions</h1>" in page and "← Transactions" not in page
    assert "No suggestions waiting." in page and "AI is off" not in page
    assert "Accept all</a>" not in page


def test_the_transactions_list_links_to_suggestions(client, pending):
    client.force_login(pending.user)
    page = client.get(reverse("transaction_list")).content.decode()
    assert "AI suggestions (1)" in page


def test_accept_and_dismiss_from_the_page(client, pending, ai_user, account, llm):  # noqa: F811
    client.force_login(ai_user)
    response = client.post(reverse("ai_suggestion_accept", args=[pending.pk]))
    assert response.status_code == 302
    pending.refresh_from_db()
    assert pending.status == SuggestionStatus.ACCEPTED
    assert pending.transaction.merchant_name == "Widget World"

    other = saved(account, "Best Buy Ca")
    llm.categories["Best Buy Ca"] = "Shopping"
    suggestions.run(ai_user, TimeBudget(60))
    second = Suggestion.objects.get(transaction=other)
    client.post(reverse("ai_suggestion_dismiss", args=[second.pk]))
    second.refresh_from_db()
    assert second.status == SuggestionStatus.DISMISSED
    other.refresh_from_db()
    assert other.category is None


def test_accept_all_from_the_page(client, pending):
    client.force_login(pending.user)
    assert (
        "Accept all 1 suggestion"
        in client.get(reverse("ai_suggestion_accept_all")).content.decode()
    )
    client.post(reverse("ai_suggestion_accept_all"))
    pending.refresh_from_db()
    assert pending.status == SuggestionStatus.ACCEPTED


def test_accept_all_touches_only_the_users_own(client, pending, bob):
    client.force_login(bob)
    client.post(reverse("ai_suggestion_accept_all"))
    pending.refresh_from_db()
    assert pending.status == SuggestionStatus.PENDING


def test_stop_renaming(client, pending):
    client.force_login(pending.user)
    client.post(reverse("ai_suggestion_accept", args=[pending.pk]))
    alias = MerchantAlias.objects.get(user=pending.user)
    page = client.get(reverse("ai_suggestions")).content.decode()
    assert reverse("ai_alias_delete", args=[alias.pk]) in page
    client.post(reverse("ai_alias_delete", args=[alias.pk]))
    assert not MerchantAlias.objects.filter(user=pending.user).exists()
    pending.transaction.refresh_from_db()
    assert pending.transaction.merchant_name == "Widget World"
