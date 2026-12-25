"""Help with the app itself: adding a key, linking a bank, importing, signing in safely
(decisions.md, "The assistant helps with the app itself").

Each `Topic` holds fixed text the app wrote, true of the pages it names, and builds its own
links. It is used two ways. A short, plain question ("add opencode go key") is answered here in
Python, at once and without the AI (`instant`). Anything longer goes to the AI, whose
`get_app_help` tool hands it the same text. The text never says anything about this user, so
the AI learns nothing from it; what depends on them (which keys they have) is only in the links,
which the page shows and the AI is never given."""

import re
from collections.abc import Callable
from dataclasses import dataclass

from django.urls import reverse

from apps.core import navigation

from . import data_rules, services
from .models import LLMCredential, Provider

# How a question names each provider.
PROVIDER_WORDS = {
    Provider.OPENCODE_GO: r"open\s?code(\s?go)?|\bgo key\b",
    Provider.GROQ: r"\bgroq\b",
    Provider.ANTHROPIC: r"\banthropic\b|\bclaude\b",
    Provider.CLOUDFLARE: r"\bcloudflare\b|\bworkers ai\b",
}
PROVIDER = "|".join(f"(?:{words})" for words in PROVIDER_WORDS.values())


@dataclass(frozen=True)
class Topic:
    key: str
    label: str
    text: str
    # (label, URL name) of the pages it's about, or a function of (user, question).
    pages: tuple | Callable = ()
    # A short question matching this is answered without the AI (empty: never), unless a word
    # about money says it may be about more than the app (`MONEY`).
    asks: str = ""
    # As `asks`, for questions that are about the app whatever else they say.
    asks_anyway: str = ""

    def is_asked(self, text):
        patterns = [self.asks_anyway] if MONEY.search(text) else [self.asks, self.asks_anyway]
        return any(p and re.search(p, text, re.IGNORECASE) for p in patterns)

    def links(self, user, question=""):
        """[{"label", "url"}], the page to go to first."""
        if callable(self.pages):
            return self.pages(user, question)
        return [_link(label, name) for label, name in self.pages]


def _link(label, url_name, *args):
    return {"label": label, "url": reverse(url_name, args=args)}


def _key_links(user, question):
    """A button for each provider named that has no key yet, then AI settings, where saved
    keys are switched."""
    saved = set(LLMCredential.objects.for_user(user).values_list("provider", flat=True))
    named = [p for p, words in PROVIDER_WORDS.items() if re.search(words, question, re.IGNORECASE)]
    missing = [p for p in named if p not in saved]
    links = [
        _link(f"Add {services.a_key_from(provider)} key", "ai_key_create", provider)
        for provider in missing
    ]
    if not named and len(saved) < len(Provider.values):
        links = [_link("Add an AI key", "ai_key_connect")]
    return [*links, _link("Open AI settings", "ai_settings")]


def _page_links(user, question):
    """A button for each page the question names ("where is my budget page"), then Settings."""
    asked = question.lower()
    named = [
        _link(f"Open {tab.label}", tab.url_name)
        for section in navigation.NAV
        for tab in section.tabs
        if not tab.flag and re.search(rf"\b{re.escape(tab.label.lower().rstrip('s'))}", asked)
    ]
    return named[:3] or [_link("Open Settings", "settings")]


def _pages_text():
    """Where everything is, from the navigation itself, so a moved page can't leave it behind."""
    lines = []
    for section in navigation.NAV:
        tabs = [tab.label for tab in section.tabs if not tab.flag]
        lines.append(f"- {section.label}" + (f": {', '.join(tabs)}" if section.show_tabs else ""))
    return "\n".join(
        [
            *lines,
            "- Settings (in the menu under your email): theme, Categories, Labels, AI settings, "
            "two-factor, password, your data",
            "Or press Ctrl K (Command K on a Mac), or the search button on a phone, and type "
            "what you're after.",
        ]
    )


TOPICS = {
    topic.key: topic
    for topic in (
        Topic(
            "ai_keys",
            "AI keys",
            "Keys go in AI settings, never in this chat. You can keep one from each provider "
            "(Groq, Cloudflare Workers AI, Anthropic, OpenCode Go) and switch between them.\n"
            "1. In AI settings, under **Add another key**, pick your provider.\n"
            "2. Paste the key there. The provider checks it before it's saved.\n"
            "3. Press **Connect and use it** to switch to it right away.\n"
            "To change which saved key the AI uses, press **Switch** beside it in AI settings. "
            "The others stay saved.",
            _key_links,
            asks=rf"\b(add|put|enter|paste|set ?up|use|using|switch|change|replace|connect|"
            rf"delete|remove|where|how (do|can|to)|swap)\b.*"
            rf"(\b(api|ai|llm|default|{PROVIDER})('s)?\s*(api\s*)?keys?\b)"
            rf"|\b(switch|change|swap)\b.*\b(to|from)\b.*({PROVIDER})"
            r"|\b(add|put|enter|paste)\b.{0,6}\b(my|a|the) key\b",
        ),
        Topic(
            "ai_off",
            "Turning the AI on or off",
            "In AI settings, press **Turn AI off**. Nothing is sent after that, your keys stay "
            "saved and everything else in Copia works as before. To turn it on again, press "
            "**Turn on with** and your provider's name there. To take a key out for good, press "
            "**Delete** beside it.",
            (("Open AI settings", "ai_settings"),),
            asks=r"\b(turn|switch|shut)\b.{0,12}\b(on|off)\b.{0,8}\b(ai|assistant)\b(?!.*\bkeys?\b)"
            r"|\b(turn|switch|shut)\b.{0,8}\b(ai|assistant)\b.{0,6}\b(on|off)\b"
            r"|\b(disable|enable|deactivate|stop using|get rid of|opt out of)\b.{0,8}"
            r"\b(ai|assistant)\b(?!.*\bkeys?\b)",
        ),
        Topic(
            "ai_cost",
            "What the AI costs",
            "Copia charges nothing. The AI runs on your own key, so any cost is between you and "
            "your provider: Groq and Cloudflare have a free plan, Anthropic charges for what you "
            "use and OpenCode Go is a subscription. The Activity page shows how much you've used "
            "and lets you set a monthly limit.",
            (("See usage and limit", "ai_activity"), ("Open AI settings", "ai_settings")),
            asks_anyway=r"\b(how much|what)\b.{0,12}\b(ai|assistant)\b.{0,6}\bcosts?\b.{0,16}$"
            r"|\bcosts?\b.{0,12}\b(ai|assistant)\b.{0,16}$"
            r"|\bis (the|this) (ai|assistant) free\b",
        ),
        Topic(
            "ai_models",
            "AI models",
            "Every task uses the best model your key offers, and follows along when you switch "
            "keys, so there's nothing to set. AI settings names the model that answers you now.\n"
            "To pick a model for one kind of task, open **Advanced: choose models per task**, "
            "in AI settings. **Use the best model for everything**, on that page, puts it back.",
            (("Open AI settings", "ai_settings"), ("Models per task", "ai_models")),
            asks=r"\b(ai|which|what|change|switch|pick|choose|best|set)\b.{0,20}\bmodels?\b"
            r"(?! of\b)",
        ),
        Topic(
            "ai_limits",
            "AI limits",
            "A provider limits how much a key may be used per minute, per day or per month. A "
            "short wait is handled for you; when a longer limit runs out, the assistant says "
            "when it resets.\n"
            "- With both a Groq and a Cloudflare key saved (both free), one takes over when the "
            "other's daily limit runs out.\n"
            "- To cap the AI yourself, set a monthly limit on the Activity page, which also "
            "shows what it has used.",
            (("See usage and limit", "ai_activity"), ("Open AI settings", "ai_settings")),
        ),
        Topic(
            "ai_privacy",
            "What the AI sees",
            "The AI is off until you turn it on, runs only with your own key, and only suggests: "
            "nothing changes until you confirm.\nIt may see:\n"
            + "\n".join(f"- {line}" for line in data_rules.ALLOWED)
            + "\nIt never sees:\n"
            + "\n".join(f"- {line}" for line in data_rules.NEVER)
            + "\nEvery request is listed on the Activity page, with what each answer looked at.\n"
            "The person who runs this app could technically read what you keep here. The privacy "
            "note says what's encrypted.",
            (("See every request", "ai_activity"), ("Read the privacy note", "privacy")),
            asks=r"\bwhat\b.{0,12}\bai\b.{0,8}\bsees?\b"
            r"|\b(is|are) my (data|info|information|details)\b.{0,12}\b(safe|private|secure)\b"
            r"|\btrain(ed|ing|s)? on my\b"
            r"|\b(can|do|does|will)\b.{0,8}\b(you|ai|it|assistant)\b.{0,8}\b(see|know|read|have|store)"
            r"\b.{0,20}\b((account|card) numbers?|bank details|passwords?|my name)\b",
        ),
        Topic(
            "banks",
            "Linking a bank",
            "Banks link through Plaid, read-only, with your own free Plaid keys. It's optional: "
            "importing statements works for any bank.\n"
            "1. Follow the Plaid setup guide to get your keys. Real banks need Plaid's free "
            "Trial plan, which Plaid reviews in about 2 to 3 business days.\n"
            "2. In Bank connections, connect the keys.\n"
            "3. Press **Link an institution** for each bank and sign in there.\n"
            "If a bank asks you to sign in again, press **Reconnect** rather than linking it a "
            "second time. If one stops updating, import its statement meanwhile.",
            (("Open bank connections", "plaid_connections"), ("Plaid setup guide", "plaid_guide")),
            asks=r"\b(link|connect|reconnect|sync|set ?up)\b.{0,20}\b(plaid|banks?|institution)\b"
            r"|\badd (my|a|another) bank\b(?! account)",
        ),
        Topic(
            "accounts",
            "Adding an account",
            "1. In Accounts, press **Add an account**.\n"
            "2. Give it a name and a type, and its balance if you know it.\n"
            "Importing a statement can add its account for you, and a linked bank adds its own. "
            "You can also tell the assistant, and confirm what it proposes. An account you no "
            "longer use is archived from its page.",
            (("Add an account", "account_create"), ("Import a statement", "import_upload")),
            asks=r"\b(how|where)\b.{0,15}\badd\b.{0,14}\baccounts?\b",
        ),
        Topic(
            "import",
            "Importing statements",
            "1. Download the transactions from your bank's site. Pick Quicken (QFX), QuickBooks "
            "(QBO) or OFX if it's offered; a CSV or the monthly PDF works too.\n"
            "2. Drop the file on any page here, or open Import statements. You can also paste "
            "the rows from your bank's page.\n"
            "3. Check the rows and confirm. Nothing is added before that, and an import can be "
            "undone from its page.\n"
            "The file is read in memory and never kept.",
            (("Import a statement", "import_upload"),),
            asks=r"\b(import|upload)\b.{0,30}\b(statements?|files?|csvs?|pdfs?|qfx|ofx|qbo)\b"
            r"|\b(how|where)\b.{0,15}\b(import|upload)\b",
        ),
        Topic(
            "transfers",
            "Transfers between your accounts",
            "Transfers between your accounts lists amounts that left one account and reached "
            "another within a few days. Mark one and neither side counts as spending or income; "
            "later ones between the same two accounts, with the same names, are then linked for "
            "you. If one isn't listed, open the transaction and press **Mark as a transfer**.\n"
            "You can also ask here, naming the two accounts, and confirm what's proposed.",
            (("Check transfers", "transfer_list"),),
        ),
        Topic(
            "phone",
            "Copia on your phone",
            "Copia installs from the browser, with no app store.\n"
            "- iPhone: open it in Safari, press Share, then **Add to Home Screen**.\n"
            "- Android: open it in Chrome, open the menu, then **Add to Home screen** or "
            "**Install app**.\n"
            "It needs a connection, since nothing is kept on the phone, and it signs you out "
            "after 30 minutes without use.",
            asks=r"\bhome ?screen\b|\binstall\b.{0,12}\b(app|copia|this)\b"
            r"|\b(get|put|use|have|open)\b.{0,20}\bon my (phone|iphone|android)\b",
        ),
        Topic(
            "security",
            "Signing in safely",
            "- Two-factor: in Settings, open **Two-factor authentication**, scan the code with an "
            "authenticator app and keep the recovery codes somewhere safe.\n"
            "- Password: in Settings, press **Change password**.\n"
            "You're signed out after 30 minutes without use, and when the browser closes.",
            (
                ("Two-factor authentication", "mfa_index"),
                ("Change password", "account_change_password"),
            ),
            asks=r"\b(two|2)[ -]?factor\b|\b2fa\b|\bauthenticator\b|\brecovery codes?\b"
            r"|\b(change|reset|update)\b.{0,10}\bpassword\b",
        ),
        Topic(
            "appearance",
            "How the app looks",
            "In Settings, under Preferences, pick a light or dark theme, or follow your device. "
            "Term mode is there too: it adds a Terms page to Plan for co-op and school terms.",
            (("Open Settings", "settings"),),
            asks=r"\b(dark|light) (mode|theme)\b|\b(change|switch)\b.{0,10}\btheme\b",
        ),
        Topic(
            "data",
            "Your data",
            "In Settings, Your data has a download of everything the app holds about you, as "
            "spreadsheet files, and deletes your whole Copia sign-in with all of it if you ever "
            "want that. The change log lists every change and whether you, the AI or the app "
            "made it.",
            (("Open your data", "your_data"), ("Change log", "audit_log")),
            asks=r"\b(export|download|back ?up)\b.{0,12}\b(my|all)\b.{0,8}\b(data|everything)\b"
            r"|\bchange ?log\b|\bhow\b.{0,12}\bexport\b"
            r"|\bexport\b.{0,20}\b(excel|csv|spreadsheets?|sheets)\b",
            asks_anyway=r"\bhow\b.{0,12}\bexport\b.{0,25}\b(excel|csv|spreadsheets?|sheets)\b",
        ),
        Topic(
            "delete_account",
            "Deleting your Copia account",
            "This is about your Copia account, not one at a bank. In Settings, open Your data and "
            "press **Delete my account…**. It deletes your sign-in and everything the app holds "
            "about you, and can't be undone; you're asked to confirm first, and the same page "
            "has a download to keep.\n"
            "To stop tracking one bank account instead, open it in Accounts and press "
            "**Archive**. Nothing changes at your bank.",
            (("Open your data", "your_data"), ("Open Accounts", "account_list")),
            asks=r"\b(delete|close|remove|cancel)\b (my|this|the) ((copia|app) )?account"
            r"( (from|on|in) (copia|here|this app|the app))?\s*[?.!]*$",
        ),
        Topic(
            "setup",
            "Setting up",
            "The short way is Set up with AI: a chat that goes through accounts, income, bills, "
            "budgets and goals one at a time. By hand:\n"
            "1. Add your accounts, link your banks or import statements.\n"
            "2. Add income and bills, so the plan knows what's coming.\n"
            "3. Set budgets for what you want to watch, then a goal.\n"
            "The checklist on Home keeps track of what's left.",
            (("Set up with AI", "ai_setup"), ("Import a statement", "import_upload")),
            asks=r"\bget(ting)? started\b"
            r"|\bset ?up (this|the|my) (app|copia)\b|\bset (this|the|my) (app|copia) up\b"
            r"|\bset ?up copia\b",
        ),
        Topic(
            "pages",
            "Finding a page",
            _pages_text(),
            _page_links,
            asks_anyway=r"\bwhere\b.{0,30}\b(page|screen|tab)\b"
            r"|\bhow\b.{0,12}\b(get to|find|open)\b.{0,20}\b(page|screen|tab)\b",
        ),
    )
}

# An instant answer is for a short question about the app: anything with an amount, or about
# money, is the AI's, even when it mentions a provider ("cancel my OpenCode Go subscription").
MAX_WORDS = 24
MONEY = re.compile(
    r"[$€£]|(?<![\w-])\d(?!fa\b|[ -]?factor)"  # an amount, not "2FA"
    r"|\b(spen[dt]\w*|paid|pay|paying|payments?|bills?|budgets?|subscri\w+|transactions?|"
    r"categor\w+|expenses?|incomes?|rent|trips?|goals?|cost\w*|pric\w+|expensive|cheap\w*|"
    r"afford|buy|bought|charged?|charges|owe|refund\w*|cancel\w*|renew\w*|months?|monthly|"
    r"weeks?|weekly|years?|yearly|e-?transfers?)\b",
    re.IGNORECASE,
)


def find(question):
    """The one topic a short, plain question about the app asks for, or None."""
    text = " ".join(question.split())
    if len(text.split()) > MAX_WORDS:
        return None
    found = [topic for topic in TOPICS.values() if topic.is_asked(text)]
    return found[0] if len(found) == 1 else None


def label(topic, user, question=""):
    """What the chat keeps with an answer that used `topic`: its name and links. The page shows
    them; the AI never gets them."""
    return {"label": f"App help: {topic.label}", "links": topic.links(user, question)}


# Buttons under one of the AI's answers, which may have read several topics to find the right one.
MAX_BUTTONS = 3
FILLER = {"open", "see", "read", "check", "change", "add", "your", "the", "an", "was", "and"}


def _words(text):
    return set(re.findall(r"[a-z0-9-]{2,}", text.casefold())) - FILLER


def buttons(labels, question, answer):
    """The links to show under an answer that read these topics (`label`s, in the order read):
    one topic's. It's the one the question asks about, else one whose page the answer names,
    else the last one read."""
    asked = {
        f"App help: {topic.label}"
        for topic in TOPICS.values()
        if topic.asks and re.search(topic.asks, question, re.IGNORECASE)
    }
    said = _words(answer)
    with_pages = [each for each in reversed(labels) if each["links"]]
    best = max(
        with_pages,
        key=lambda each: (
            each["label"] in asked,
            any(_words(link["label"]) <= said for link in each["links"]),
        ),
        default={"links": []},
    )
    return best["links"][:MAX_BUTTONS]
