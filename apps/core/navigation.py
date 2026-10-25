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


@dataclass(frozen=True)
class Group:
    label: str
    items: tuple[Item, ...]


NAV = (
    Group(
        "Overview",
        (
            Item("Dashboard", "home"),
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
            Item("Budgets", "budget_list"),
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


def groups_for(path):
    """NAV as template-ready dicts, each item with its URL and `current` (its aria-current)."""
    return [
        {
            "label": group.label,
            "items": [
                {"label": item.label, "url": url, "current": current(path, url, item.section)}
                for item in group.items
                for url in [reverse(item.url_name)]
            ],
        }
        for group in NAV
    ]


def theme_of(request):
    """The theme saved in the cookie, or "system" (follow the device) for anything else."""
    theme = request.COOKIES.get(THEME_COOKIE)
    return theme if theme in THEMES else "system"
