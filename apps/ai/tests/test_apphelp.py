"""Help with the app itself (ISSUE-17): short questions answered at once by the app, longer ones
by the AI from the same text, and a key typed into the chat never kept."""

import json
import re

import pytest
from django.contrib.staticfiles import finders
from django.urls import reverse

from apps.ai import apphelp, chat, data_rules, scanner, services, setup
from apps.ai.models import AIProposal, ChatMessage, Conversation, LLMCallLog, Provider
from apps.ai.providers import RawToolCall
from apps.core.audit import Actor
from apps.core.timebudget import TimeBudget

from .conftest import make_key, reply

pytestmark = pytest.mark.django_db

FAKE_KEY = "gsk_" + "FakeKey1234" * 3


@pytest.mark.parametrize(
    "question, topic",
    [
        ("add opencodego key", "ai_keys"),  # the user's own words
        ("add my open code go key", "ai_keys"),
        ("Where do I put my API key?", "ai_keys"),
        ("How do I switch AI keys?", "ai_keys"),
        ("How do I add another AI key?", "ai_keys"),
        ("Ive already added a groq key and I want to switch to my open code go key", "ai_keys"),
        ("switch from groq to claude", "ai_keys"),
        ("change my default key", "ai_keys"),
        ("which model are you using?", "ai_models"),
        ("use the best AI model", "ai_models"),
        ("How do I link my bank?", "banks"),
        ("connect plaid", "banks"),
        ("add another bank", "banks"),
        ("how do I import a statement", "import"),
        ("Where do I upload my CSV?", "import"),
        ("How do I put this on my home screen", "phone"),
        ("install the app", "phone"),
        ("turn on 2fa", "security"),
        ("set up two-factor", "security"),
        ("set up 2-factor", "security"),
        ("change my password", "security"),
        ("is there a dark mode", "appearance"),
        ("export all my data", "data"),
        ("What does the AI see?", "ai_privacy"),
        ("is my data safe?", "ai_privacy"),
        ("how do I get started", "setup"),
        ("help me set up the app", "setup"),
        ("how do i turn off the ai", "ai_off"),
        ("Turn the assistant off", "ai_off"),
        ("can I disable AI?", "ai_off"),
        ("how do i add my key", "ai_keys"),
        ("how much does the ai cost", "ai_cost"),
        ("can you see my bank account number", "ai_privacy"),
        ("how do i add an account", "accounts"),
        ("how do i delete my account", "delete_account"),
        ("How do I delete my Copia account?", "delete_account"),
        ("delete my account from here", "delete_account"),
        ("how do i export to excel", "data"),
        ("how do I export my transactions to Excel?", "data"),
        ("where is my budget page", "pages"),
    ],
)
def test_short_questions_about_the_app_find_their_topic(question, topic):
    assert apphelp.find(question).key == topic


@pytest.mark.parametrize(
    "question",
    [
        "How much did I spend on dining?",
        "Cancel my OpenCode Go subscription",
        "add OpenCode Go",  # could be the subscription: the AI asks
        "How much does my OpenCode Go key cost me a month?",
        "I paid $14.50 for a house key",
        "add a bank account",  # an account to track: the AI proposes one
        "my phone bill went up",
        "connect rent to my BMO budget",
        "which model of car can I afford",
        "add a transaction for a key",
        "change my rent to 900",
        "mark my transfers from BMO to CIBC",
        "import 5 statements and set up my plan",
        "delete my savings account",
        "delete my account at BMO",
        "delete my account with $50 in it",
        "how do I delete my BMO account",
        "how do I add $50 to my account",
        "what did the AI cost me in my subscriptions and where can I cut back",
        "turn off my Netflix",
        # Two topics: the AI can answer both.
        "how do I add an API key and link my bank",
        # Long: more than a plain question.
        "How do I add an API key? " + "I have tried a few things that did not work. " * 3,
    ],
)
def test_anything_about_money_or_unclear_is_left_to_the_ai(question):
    assert apphelp.find(question) is None


def ask(user, text, conversation=None):
    return chat.ask(user, conversation, text, TimeBudget(200))


def test_adding_a_key_is_answered_at_once_with_the_right_button(ai_user, fake_llm):
    turn = ask(ai_user, "add opencodego key")
    assert not fake_llm.calls and not LLMCallLog.objects.exists()
    assert not AIProposal.objects.exists()
    assert turn.answer.by_app and turn.answer.content == apphelp.TOPICS["ai_keys"].text
    assert turn.answer.tools_used[0]["links"] == [
        {
            "label": "Add an OpenCode Go key",
            "url": reverse("ai_key_create", args=[Provider.OPENCODE_GO]),
        },
        {"label": "Open AI settings", "url": reverse("ai_settings")},
    ]


def test_the_page_asked_for_has_its_button(ai_user, fake_llm):
    links = ask(ai_user, "where is my budget page").answer.tools_used[0]["links"]
    assert links == [{"label": "Open Budgets", "url": reverse("budget_list")}]
    links = ask(ai_user, "where is the page for my password").answer.tools_used[0]["links"]
    assert [link["label"] for link in links] == ["Open Settings"]
    assert not fake_llm.calls


def test_deleting_my_account_means_the_copia_one(client, ai_user, fake_llm):
    turn = ask(ai_user, "how do I delete my account?")
    assert turn.answer.content.startswith("This is about your Copia account, not one at a bank.")
    [button, _] = turn.answer.tools_used[0]["links"]
    client.force_login(ai_user)
    assert "Delete my account…</a>" in client.get(button["url"]).content.decode()
    assert not fake_llm.calls and not AIProposal.objects.exists()


def test_the_ai_can_be_turned_off_where_the_answer_says(client, ai_user):
    client.force_login(ai_user)
    page = client.get(reverse("ai_settings")).content.decode()
    assert "Turn AI off</button>" in page and ">Delete</a>" in page
    client.post(reverse("ai_toggle"), {"enabled": "off"})
    assert ">Turn on with Groq</button>" in client.get(reverse("ai_settings")).content.decode()


def test_a_saved_key_points_at_the_switch(ai_user, fake_llm):
    make_key(ai_user, Provider.OPENCODE_GO)
    links = ask(ai_user, "switch to my opencode go key").answer.tools_used[0]["links"]
    assert [link["label"] for link in links] == ["Open AI settings"]
    links = ask(ai_user, "add another AI key").answer.tools_used[0]["links"]
    assert [link["label"] for link in links] == ["Add an AI key", "Open AI settings"]


def test_an_instant_answer_carries_on_the_same_chat(ai_user, fake_llm):
    fake_llm.replies = [reply("Hello."), reply("You're welcome.")]
    first = ask(ai_user, "Hello")
    second = ask(ai_user, "How do I link my bank?", first.conversation)
    assert second.conversation == first.conversation and len(fake_llm.calls) == 1
    ask(ai_user, "Thanks", first.conversation)
    said = [m["content"] for m in fake_llm.calls[-1][3].messages]
    assert apphelp.TOPICS["banks"].text in said  # the AI knows what the user was told
    assert Conversation.objects.count() == 1


def test_the_guided_setup_chat_keeps_its_topic(ai_user, fake_llm):
    fake_llm.replies = [reply("Let's do accounts first.")]
    conversation = setup.start(ai_user)
    ask(ai_user, "how do I get started", conversation)
    assert len(fake_llm.calls) == 1


def test_a_longer_question_gets_the_same_text_from_the_tool(ai_user, fake_llm):
    question = (
        "I put in a groq key last month and now I want to use my opencode go key for everything "
        "instead, where is that?"
    )
    fake_llm.replies = [
        reply(tool_calls=[RawToolCall("c1", "get_app_help", '{"topic": "ai_keys"}')]),
        reply("In AI settings, add the key and press Connect and use it."),
    ]
    turn = ask(ai_user, question)
    assert not turn.answer.by_app
    label = turn.answer.tools_used[0]
    assert label["label"] == "App help: AI keys"
    assert label["links"][0]["label"] == "Add an OpenCode Go key"
    result = json.loads(fake_llm.calls[1][3].messages[-1]["content"])
    assert result == {"topic": "AI keys", "answer": apphelp.TOPICS["ai_keys"].text}
    assert "/ai/keys/" not in json.dumps([c[3].messages for c in fake_llm.calls])


def test_an_unknown_topic_is_an_error_the_ai_can_fix(ai_user):
    with pytest.raises(chat.ToolInputError, match="Topics: ai_keys"):
        chat.run_tool(ai_user, "get_app_help", {"topic": "weather"}, None)


def test_a_key_typed_into_the_chat_is_never_kept_sent_or_shown(client, ai_user, fake_llm):
    client.force_login(ai_user)
    for url in ("ai_chat", "ai_panel"):
        response = client.post(
            reverse(url), {"message": f"add my key {FAKE_KEY}"}, headers={"HX-Request": "true"}
        )
        html = response.content.decode()
        assert "That looks like an API key, so nothing was sent or saved." in html
        assert '<a href="/ai/">Open AI settings</a></li>' in html
        assert FAKE_KEY not in html
    assert not ChatMessage.objects.exists() and not fake_llm.calls


def test_the_panel_shows_who_answered_and_the_buttons(client, ai_user, fake_llm):
    client.force_login(ai_user)
    html = client.post(
        reverse("ai_panel"), {"message": "add opencodego key"}, headers={"HX-Request": "true"}
    ).content.decode()
    assert '<p class="chat-who">Copia</p>' in html
    assert "Answered by the app. Nothing was sent to the AI." in html
    assert re.search(r'href="/ai/keys/new/opencode_go/">Add an OpenCode Go key</a>', html)
    assert "Looked at" not in html and "Open this scenario" not in html


def test_an_answer_that_read_many_topics_shows_one_topics_buttons(client, ai_user, fake_llm):
    topics = ["security", "ai_keys", "ai_models", "banks", "ai_privacy"]
    calls = [RawToolCall(t, "get_app_help", json.dumps({"topic": t})) for t in topics]
    fake_llm.replies = [
        reply(tool_calls=calls),
        reply("Open AI settings and press Turn off."),
    ]
    client.force_login(ai_user)
    asked = "how do I turn off the thing that answers me when I pay my bills"
    html = client.post(
        reverse("ai_panel"), {"message": asked}, headers={"HX-Request": "true"}
    ).content.decode()
    assert '<p class="note">Looked at: App help</p>' in html
    assert "&#x27;label&#x27;" not in html and "{" not in html.split('class="chat-log"')[1][:3000]
    (row,) = re.findall(r'<p class="chat-links">(.*?)</p>', html)
    assert re.findall(r">([^<]+)</a>", row) == ["Open AI settings", "Models per task"]


@pytest.mark.parametrize(
    "question, answer, shown",
    [
        ("how do i add an ai key", "Go to Settings.", "Add an AI key"),  # what was asked
        ("where is it", "It's in Bank connections.", "Open bank connections"),  # what it names
        ("where is it", "It's there.", "Import a statement"),  # else the last one read
    ],
)
def test_the_buttons_fit_the_answer(ai_user, question, answer, shown):
    read = [apphelp.label(apphelp.TOPICS[t], ai_user) for t in ("ai_keys", "banks", "import")]
    assert apphelp.buttons(read, question, answer)[0]["label"] == shown


def test_the_question_can_still_go_to_the_ai(client, ai_user, fake_llm):
    client.force_login(ai_user)
    asked = "switch my plan from claude to something else"
    client.post(reverse("ai_chat"), {"message": asked})
    conversation = Conversation.objects.get()
    page = client.get(conversation.get_absolute_url()).content.decode()
    assert "Not what you meant? Ask the AI" in page
    fake_llm.replies = [reply("Which plan do you mean?")]
    client.post(conversation.get_absolute_url(), {"message": asked, "ai": "1"})
    assert len(fake_llm.calls) == 1
    page = client.get(conversation.get_absolute_url()).content.decode()
    assert "Which plan do you mean?" in page and "Ask the AI" not in page


@pytest.mark.parametrize("topic", apphelp.TOPICS.values(), ids=lambda topic: topic.key)
def test_every_topic_is_safe_to_send_and_its_pages_open(client, ai_user, topic):
    assert not scanner.scan(topic.text)
    assert len(topic.text) < 1500
    client.force_login(ai_user)
    links = topic.links(ai_user)
    assert links or topic.key == "phone"  # the browser's own menu
    for link in links:
        assert client.get(link["url"]).status_code in (200, 302), link["url"]


def page(client, name, *args):
    return " ".join(client.get(reverse(name, args=args)).content.decode().split())


def test_the_words_the_help_quotes_are_on_the_pages(client, ai_user):
    """The steps name buttons and headings: a renamed one fails here."""
    make_key(ai_user, Provider.ANTHROPIC)
    client.force_login(ai_user)
    settings = page(client, "ai_settings")
    for words in ("Add another key", "Switch to Anthropic", "Advanced: choose models per task"):
        assert words in settings, words
    assert "Connect and use it" in page(client, "ai_key_connect")
    services.set_task_models(
        Actor.for_user(ai_user), {"chat": f"{Provider.ANTHROPIC}:claude-haiku-5-5"}
    )
    assert "Use the best model for everything" in page(client, "ai_models")
    assert "Plaid setup guide" in page(client, "plaid_connections")
    assert "Trial plan" in page(client, "plaid_guide")
    general = page(client, "settings")
    for words in ("Preferences", "Two-factor authentication", "Change password", "Your data"):
        assert words in general, words
    for words in ("Term mode", "Change log", "Set up with AI"):
        assert words in general, words
    assert "Transfers between your accounts" in page(client, "transfer_list")
    for line in (*data_rules.ALLOWED, *data_rules.NEVER):
        assert line in apphelp.TOPICS["ai_privacy"].text
    assert finders.find("js/palette.js")


def test_the_pages_topic_follows_the_navigation():
    text = apphelp.TOPICS["pages"].text
    assert "- Spending: Transactions, Budgets, Insights, Trends" in text
    assert "- Home\n" in text and "Terms" not in text.split("- Accounts")[0]
