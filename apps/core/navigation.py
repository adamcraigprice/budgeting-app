"""The app's navigation: five sections in the sidebar (a bottom bar on phones), each with a row
of tabs for its pages. A new page slots in by adding a `Tab` to its section here (`more=True`
puts it in the row's "More" menu); base.html draws whatever this lists, and marks the section
and tab whose pages hold the current path. Set-up-once pages (AI settings, Categories, Labels,
column mappings, two-factor, your data) are in no section: they belong to Settings, which is in
the account menu, and `SETTINGS` says which of the Settings page's groups each sits in.

`commands` lists the same pages for the search-or-ask palette (static/js/palette.js), after the
things people come to add (`ACTIONS`)."""

from dataclasses import dataclass

from django.urls import reverse

THEMES = ("system", "light", "dark")
THEME_COOKIE = "theme"


@dataclass(frozen=True)
class Tab:
    label: str
    url_name: str
    prefixes: tuple[str, ...] = ()  # path prefixes for the tab's pages, beyond its own URL
    flag: str = ""  # shown only when this flag is on (a user setting, like "term_mode")
    more: bool = False  # listed in the row's "More" menu instead of the row
    # The key the assistant panel sends for the tab's pages (never their content): it picks
    # the chat's toolset and starter questions. Every key is in `ai.toolsets.PAGES`.
    page: str = ""


@dataclass(frozen=True)
class Section:
    label: str
    icon: str  # a symbol in static/vendor/icons.svg (the ICONS list in scripts/vendor_assets.sh)
    tabs: tuple[Tab, ...]  # the first tab is where the sidebar's link goes
    show_tabs: bool = True  # Home is one page: no row


NAV = (
    Section("Home", "house", (Tab("Home", "home", page="home"),), show_tabs=False),
    Section(
        "Assistant",
        "sparkles",
        (
            Tab("Chat", "ai_chat"),
            Tab("Proposals", "ai_proposals"),
            Tab("Suggestions", "ai_suggestions"),
            Tab("Activity", "ai_activity"),
        ),
    ),
    Section(
        "Spending",
        "receipt",
        (
            Tab("Transactions", "transaction_list", page="transactions"),
            Tab("Budgets", "budget_list", page="budgets"),
            Tab("Insights", "insights", page="insights"),
            Tab("Trends", "trends", page="trends"),
        ),
    ),
    Section(
        "Plan",
        "target",
        (
            Tab("Monthly plan", "plan", page="plan"),
            Tab("Goals & funds", "goal_list", prefixes=("/budgets/funds/",), page="goals"),
            Tab("Bills", "recurring", page="recurring"),
            Tab("Runway", "runway", page="runway"),
            Tab("Scenarios", "scenarios", more=True, page="scenarios"),
            Tab("Trips", "trip_list", more=True, page="trips"),
            Tab("Terms", "terms", flag="term_mode", more=True, page="terms"),
            Tab("Contribution room", "contribution_room", more=True, page="room"),
        ),
    ),
    Section(
        "Accounts",
        "landmark",
        (
            Tab("Accounts", "account_list", prefixes=("/banking/",), page="accounts"),
            Tab("Net worth", "net_worth", page="net_worth"),
            Tab("Import", "import_list", page="imports"),
            Tab("Bank connections", "plaid_connections", page="connections"),
            Tab("Returns", "investment_returns", more=True, page="returns"),
        ),
    ),
)


@dataclass(frozen=True)
class Group:
    """One group of links on the Settings page, and the pages it leads to."""

    label: str
    anchor: str  # the group's heading id on the Settings page
    prefixes: tuple[str, ...] = ()


SETTINGS_URL_NAME = "settings"
SETTINGS = (
    Group("Preferences", "preferences", ("/settings/fhsa/",)),
    Group("Organize", "organize", ("/categories/", "/labels/", "/imports/mappings/")),
    # /ai/ is AI settings, keys and models; the Assistant section's tabs (/ai/chat/ and so
    # on) cover more of their own paths, so they keep them.
    Group("Assistant", "assistant", ("/ai/",)),
    Group(
        "Security",
        "security",
        ("/accounts/2fa/", "/accounts/password/change/", "/accounts/reauthenticate/"),
    ),
    Group("Your data", "your-data", ("/privacy/", "/settings/data/", "/settings/changes/")),
    Group("Getting started", "getting-started"),
)


@dataclass(frozen=True)
class Command:
    """Something the palette can open. `words` are other names people type for it."""

    label: str
    url_name: str
    words: str = ""
    icon: str = "plus"
    hint: str = ""  # where it is
    args: tuple = ()  # the URL's own arguments


ACTIONS = (
    Command("Import a statement", "import_upload", "upload csv pdf qfx ofx bank file", "upload"),
    Command("Add a transaction", "transaction_create", "cash purchase spent expense"),
    Command("Add a budget", "budget_create", "limit cap category"),
    Command("Add a recurring expense", "expense_create", "bill rent subscription"),
    Command("Add income", "income_create", "pay salary job paycheque"),
    Command("Add a goal", "goal_create", "save savings target"),
    Command("Add an account", "account_create", "cash wallet card balance"),
    Command("Plan a trip", "trip_create", "travel vacation holiday"),
)
# Other names people type for a page.
PAGE_WORDS = {
    "transaction_list": "spending purchases history edit delete transaction",
    "budget_list": "limits caps left",
    "insights": "check-in alerts",
    "trends": "charts projection savings rate months",
    "plan": "income expenses month",
    "goal_list": "sinking funds savings",
    "recurring": "subscriptions recurring rent phone internet insurance",
    "runway": "how long savings last",
    "scenarios": "what if",
    "contribution_room": "tfsa fhsa rrsp tuition",
    "account_list": "balances cards",
    "net_worth": "assets debt",
    "import_list": "statements uploads undo import",
    "plaid_connections": "plaid banks sync link",
    "investment_returns": "investments holdings",
}
# Pages with no tab of their own.
MORE_COMMANDS = (
    Command(
        "Transfers between your accounts",
        "transfer_list",
        "e-transfer moved money own accounts match pair",
        "receipt",
        "Spending",
    ),
    Command("Settings", "settings", "theme dark light term mode password", "settings"),
    Command("Categories", "category_list", "rename", "settings", "Settings"),
    Command("Labels", "label_list", "merchant names e-transfer", "settings", "Settings"),
    Command(
        "AI settings",
        "ai_settings",
        "api key provider switch default model groq cloudflare anthropic claude opencode go",
        "settings",
        "Settings",
    ),
    Command(
        "Add an AI key",
        "ai_key_connect",
        "connect new api key provider",
        "sparkles",
        "AI settings",
    ),
    # A key per provider, so searching its name opens the form with it picked (the Replace page
    # when there's a key already).
    Command(
        "Add your Groq key", "ai_key_create", "connect ai api", "sparkles", "AI settings", ("groq",)
    ),
    Command(
        "Add your Cloudflare key",
        "ai_key_create",
        "connect ai api token workers",
        "sparkles",
        "AI settings",
        ("cloudflare",),
    ),
    Command(
        "Add your Anthropic key",
        "ai_key_create",
        "connect ai api claude",
        "sparkles",
        "AI settings",
        ("anthropic",),
    ),
    Command(
        "Add your OpenCode Go key",
        "ai_key_create",
        "connect ai api opencodego",
        "sparkles",
        "AI settings",
        ("opencode_go",),
    ),
    Command(
        "Choose AI models per task", "ai_models", "advanced best model", "settings", "AI settings"
    ),
    Command(
        "Two-factor authentication",
        "mfa_index",
        "2fa security authenticator",
        "settings",
        "Settings",
    ),
    Command("Your data", "your_data", "export download delete backup", "settings", "Settings"),
    Command("Plaid setup guide", "plaid_guide", "link bank keys help", "landmark", "Accounts"),
    Command("Sign out", "account_logout", "log out logout sign off", "arrow-right"),
)
# Shown before anything is typed: the actions and the first pages of each section with money in
# it (the Assistant is one press away on every page).
PAGES_FIRST = 2


def commands(flags=frozenset()):
    """What the palette offers, as template-ready dicts: `label`, `url`, `words`, `icon`, `hint`
    `first` (shown before anything is typed), `adds` (a form for something new) and `signs_out`.
    Tabs whose flag isn't on are left out."""

    def row(command, first):
        return {
            "label": command.label,
            "url": reverse(command.url_name, args=command.args),
            "words": command.words,
            "icon": command.icon,
            "hint": command.hint,
            "first": first,
            "adds": command in ACTIONS,
            "signs_out": command.url_name == "account_logout",
        }

    rows = [row(action, True) for action in ACTIONS]
    for section in NAV:
        for index, tab in enumerate(section.tabs):
            if tab.flag and tab.flag not in flags:
                continue
            hint = section.label if section.show_tabs else ""
            words = PAGE_WORDS.get(tab.url_name, "")
            found = Command(tab.label, tab.url_name, words, section.icon, hint)
            rows.append(row(found, section.show_tabs and tab.page != "" and index < PAGES_FIRST))
    return rows + [row(found, False) for found in MORE_COMMANDS]


# Pages under Settings and their key for the assistant panel (the sign-in pages send none).
SETTINGS_PAGES = (
    ("/categories/", "categories"),
    ("/labels/", "labels"),
    ("/settings/", "settings"),
    ("/ai/", "settings"),
    ("/privacy/", "settings"),
)


def current(path, url, prefixes=()):
    """A link's aria-current: "page" on its own URL, "true" anywhere else among its pages (under
    its URL, as `/budgets/new/` is under Budgets, or under one of `prefixes`), None outside
    them. Home's pages are itself only."""
    if path == url:
        return "page"
    if any(prefix != "/" and path.startswith(prefix) for prefix in (url, *prefixes)):
        return "true"
    return None


def _cover(path, url, prefixes):
    """How much of `path` the tab's own URL or prefixes cover (the longest wins)."""
    if path == url:
        return len(path) + 1  # its own URL beats a prefix of the same length
    return max(
        (len(prefix) for prefix in (url, *prefixes) if prefix != "/" and path.startswith(prefix)),
        default=0,
    )


def layout_for(path, flags=frozenset()):
    """NAV as template-ready dicts: `sections` (label, icon, url, current) for the sidebar, and
    `section`, the one holding the current path (label, its row's `tabs`, the `more` menu's
    tabs and `more_label`, the menu's button text: the current tab's label when it's in the
    menu), or None on a page outside every section or in one without a row. Tabs whose flag
    isn't in `flags` are left out. Only one tab is current: when tabs overlap (Runway at
    /planning/runway/ sits inside Monthly plan's /planning/; sinking funds at /budgets/funds/
    are Goals & funds', not Budgets'), the one covering the most of the path wins.

    `settings` is the account menu's Settings link (url, current) and, on a page one of the
    Settings groups leads to, `group` (label, url: the group's heading on the Settings page)
    for the trail base.html draws where a section's tab row would be. A Settings page marks no
    section, and column mappings (/imports/mappings/) are Settings', not the Import tab's.

    `page` is the current page's key for the assistant panel: its tab's `page`, a Settings
    page's own key (`SETTINGS_PAGES`), or "" where there is none."""
    shown = [
        (section, tab, reverse(tab.url_name))
        for section in NAV
        for tab in section.tabs
        if not tab.flag or tab.flag in flags
    ]
    best = max(shown, key=lambda row: _cover(path, row[2], row[1].prefixes), default=None)
    covered = _cover(path, best[2], best[1].prefixes) if best else 0
    settings = _settings_for(path)
    if not covered or settings["cover"] > covered:
        best = None
    else:
        settings |= {"current": None, "group": None}
    del settings["cover"]
    here = best[0] if best else None
    if best:
        page = best[1].page
    else:
        page = next((key for prefix, key in SETTINGS_PAGES if path.startswith(prefix)), "")

    sections = []
    for section in NAV:
        url = reverse(section.tabs[0].url_name)
        state = None
        if section is here:
            state = "page" if path == url else "true"
        sections.append(
            {"label": section.label, "icon": section.icon, "url": url, "current": state}
        )

    detail = None
    if here and here.show_tabs:
        tabs = [
            {
                "label": tab.label,
                "url": url,
                "more": tab.more,
                "current": current(path, url, tab.prefixes) if tab is best[1] else None,
            }
            for section, tab, url in shown
            if section is here
        ]
        more = [tab for tab in tabs if tab["more"]]
        detail = {
            "label": here.label,
            "tabs": [tab for tab in tabs if not tab["more"]],
            "more": more,
            "more_label": next((tab["label"] for tab in more if tab["current"]), "More"),
            "more_current": any(tab["current"] for tab in more),
        }
    return {"sections": sections, "section": detail, "settings": settings, "page": page}


def _settings_for(path):
    """The Settings link for `path`: current on the Settings page ("page") and on the pages
    its groups lead to ("true", with the group), and `cover`, how much of the path that match
    holds, for `layout_for` to weigh against the sections' tabs."""
    url = reverse(SETTINGS_URL_NAME)
    found = {"url": url, "current": None, "group": None, "cover": 0}
    if path == url:
        return found | {"current": "page", "cover": len(path) + 1}
    cover, group = max(
        (
            (len(prefix), group)
            for group in SETTINGS
            for prefix in group.prefixes
            if path.startswith(prefix)
        ),
        key=lambda pair: pair[0],
        default=(0, None),
    )
    if group:
        found["group"] = {"label": group.label, "url": f"{url}#{group.anchor}"}
    elif path.startswith(url):
        cover = len(url)  # a settings action with no page of its own
    if cover:
        found |= {"current": "true", "cover": cover}
    return found


def theme_of(request):
    """The theme saved in the cookie, or "system" (follow the device) for anything else."""
    theme = request.COOKIES.get(THEME_COOKIE)
    return theme if theme in THEMES else "system"
