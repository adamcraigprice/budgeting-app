"""The sidebar's grouped navigation. A new page slots in by adding an `Item` to its group here;
base.html draws whatever this lists, and marks the item whose section holds the current path."""

from dataclasses import dataclass

from django.urls import reverse

THEMES = ("system", "light", "dark")
THEME_COOKIE = "theme"


@dataclass(frozen=True)
class Item:
    label: str
    url_name: str
    section: str = ""  # a path prefix for the item's pages, when wider than its own URL
    flag: str = ""  # shown only when this flag is on (a user setting, like "term_mode")


@dataclass(frozen=True)
class Group:
    label: str
    items: tuple[Item, ...]


NAV = (
    Group(
        "Overview",
        (
            Item("Dashboard", "home"),
            Item("Insights", "insights", section="/insights/"),
            Item("Trends", "trends"),
            Item("Net worth", "net_worth"),
            Item("Ask AI", "ai_chat", section="/ai/chat/"),
        ),
    ),
    Group(
        "Money",
        (
            Item("Accounts", "account_list", section="/banking/"),
            Item("Transactions", "transaction_list"),
            Item("Import", "import_list"),
            Item("Bank connections", "plaid_connections"),
        ),
    ),
    Group(
        "Planning",
        (
            Item("Monthly plan", "plan", section="/planning/"),
            Item("Runway", "runway"),
            Item("Terms", "terms", flag="term_mode"),
            Item("Scenarios", "scenarios"),
            Item("Trips", "trip_list", section="/planning/trips/"),
            Item("Recurring & subscriptions", "recurring", section="/planning/recurring/"),
            Item("Budgets", "budget_list"),
            Item("Sinking funds", "fund_list", section="/budgets/funds/"),
            Item("Goals", "goal_list", section="/planning/goals/"),
            Item("Contribution room", "contribution_room", section="/planning/contributions/"),
            Item("Categories", "category_list"),
            Item("Labels", "label_list"),
        ),
    ),
)


def current(path, url, section=""):
    """The item's aria-current: "page" on its own URL, "true" anywhere else in its section (its
    `section` prefix, else its URL: `/budgets/new/` is under Budgets), None outside it. Home's
    section is itself only."""
    if path == url:
        return "page"
    prefix = section or url
    if prefix != "/" and path.startswith(prefix):
        return "true"
    return None


def _prefix_length(path, url, section):
    """How much of `path` the item's own URL or section covers (the longer one wins)."""
    if path == url or (url != "/" and path.startswith(url)):
        return len(url) + 1  # its own URL beats a section of the same length
    return len(section)


def groups_for(path, flags=frozenset()):
    """NAV as template-ready dicts, each item with its URL and `current` (its aria-current),
    leaving out items whose flag isn't in `flags`. Only one item is current: when sections
    overlap (Runway at /planning/runway/ sits inside Monthly plan's /planning/), the item
    covering the most of the path wins."""
    items = [
        (item, url, current(path, url, item.section))
        for group in NAV
        for item in group.items
        if not item.flag or item.flag in flags
        for url in [reverse(item.url_name)]
    ]
    marked = [(item, url) for item, url, value in items if value]
    best = max(
        marked, key=lambda pair: _prefix_length(path, pair[1], pair[0].section), default=None
    )
    return [
        {
            "label": group.label,
            "items": [
                {
                    "label": item.label,
                    "url": url,
                    "current": value if best and best[0] is item else None,
                }
                for item, url, value in items
                if item in group.items
            ],
        }
        for group in NAV
    ]


def theme_of(request):
    """The theme saved in the cookie, or "system" (follow the device) for anything else."""
    theme = request.COOKIES.get(THEME_COOKIE)
    return theme if theme in THEMES else "system"
