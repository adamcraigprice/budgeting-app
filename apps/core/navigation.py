"""The app's navigation: five sections in the sidebar (a bottom bar on phones), each with a row
of tabs for its pages. A new page slots in by adding a `Tab` to its section here (`more=True`
puts it in the row's "More" menu); base.html draws whatever this lists, and marks the section
and tab whose pages hold the current path. Set-up-once pages (Settings, AI settings, Categories,
Labels) are in no section: they're reached from Settings in the account menu."""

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


@dataclass(frozen=True)
class Section:
    label: str
    tabs: tuple[Tab, ...]  # the first tab is where the sidebar's link goes
    show_tabs: bool = True  # Home is one page: no row


NAV = (
    Section("Home", (Tab("Home", "home"),), show_tabs=False),
    Section(
        "Assistant",
        (
            Tab("Chat", "ai_chat"),
            Tab("Proposals", "ai_proposals"),
            Tab("Suggestions", "ai_suggestions"),
            Tab("Activity", "ai_activity"),
        ),
    ),
    Section(
        "Spending",
        (
            Tab("Transactions", "transaction_list"),
            Tab("Budgets", "budget_list"),
            Tab("Insights", "insights"),
            Tab("Trends", "trends"),
        ),
    ),
    Section(
        "Plan",
        (
            Tab("Monthly plan", "plan"),
            Tab("Goals & funds", "goal_list", prefixes=("/budgets/funds/",)),
            Tab("Bills", "recurring"),
            Tab("Runway", "runway"),
            Tab("Scenarios", "scenarios", more=True),
            Tab("Trips", "trip_list", more=True),
            Tab("Terms", "terms", flag="term_mode", more=True),
            Tab("Contribution room", "contribution_room", more=True),
        ),
    ),
    Section(
        "Accounts",
        (
            Tab("Accounts", "account_list", prefixes=("/banking/",)),
            Tab("Net worth", "net_worth"),
            Tab("Import", "import_list"),
            Tab("Bank connections", "plaid_connections"),
        ),
    ),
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
    """NAV as template-ready dicts: `sections` (label, url, current) for the sidebar, and
    `section`, the one holding the current path (label, its row's `tabs`, the `more` menu's
    tabs and `more_label`, the menu's button text: the current tab's label when it's in the
    menu), or None on a page outside every section or in one without a row. Tabs whose flag
    isn't in `flags` are left out. Only one tab is current: when tabs overlap (Runway at
    /planning/runway/ sits inside Monthly plan's /planning/; sinking funds at /budgets/funds/
    are Goals & funds', not Budgets'), the one covering the most of the path wins."""
    shown = [
        (section, tab, reverse(tab.url_name))
        for section in NAV
        for tab in section.tabs
        if not tab.flag or tab.flag in flags
    ]
    best = max(shown, key=lambda row: _cover(path, row[2], row[1].prefixes), default=None)
    if best and not _cover(path, best[2], best[1].prefixes):
        best = None
    here = best[0] if best else None

    sections = []
    for section in NAV:
        url = reverse(section.tabs[0].url_name)
        state = None
        if section is here:
            state = "page" if path == url else "true"
        sections.append({"label": section.label, "url": url, "current": state})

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
    return {"sections": sections, "section": detail}


def theme_of(request):
    """The theme saved in the cookie, or "system" (follow the device) for anything else."""
    theme = request.COOKIES.get(THEME_COOKIE)
    return theme if theme in THEMES else "system"
