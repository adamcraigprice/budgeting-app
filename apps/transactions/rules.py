"""Category suggestions for imported (and later synced) rows: the user's learned merchant rules
first, then built-in keyword rules. Each suggestion carries a confidence, and one below
LOW_CONFIDENCE is flagged for the user to check."""

import re
from dataclasses import dataclass
from decimal import Decimal

from .models import Category, CategoryKind, CategorySource, MerchantRule, merchant_key

EXACT = Decimal("1.00")  # a learned rule for this exact merchant
DEFAULT = Decimal("0.70")  # a built-in keyword rule
PARTIAL = Decimal("0.60")  # a learned rule for a merchant whose name starts the same way
LOW_CONFIDENCE = Decimal("0.80")
# A learned rule's name must be at least this long to match other merchants by prefix.
MIN_PARTIAL_KEY = 4

IN, OUT = "in", "out"
MOVE = "move"  # either way, between the user's own accounts

# (keywords, default category name, direction, MOVE, or None for either). The first rule with a
# keyword that appears as whole words in the cleaned merchant wins, so specific ones go first.
# A rule names a default category; if the user renamed or deleted it, the rule does nothing.
DEFAULT_RULES = [
    # Paying off a card is neither spending nor income, even when only the card is imported.
    (
        ("payment thank you", "payment - thank you", "payment received", "paiement merci",
         "credit card payment", "card payment", "visa payment", "mastercard payment"),
        "Transfer",
        MOVE,
    ),
    (("payroll", "direct deposit", "salary"), "Pay", IN),
    (("interest", "dividend", "distribution"), "Interest & dividends", IN),
    (
        ("monthly fee", "service fee", "service charge", "annual fee", "overdraft", "nsf",
         "interest charge", "interest", "fee"),
        "Fees & interest",
        OUT,
    ),
    (
        ("uber eats", "doordash", "skipthedishes", "skip the dishes", "tim hortons", "starbucks",
         "second cup", "mcdonald's", "mcdonalds", "a&w", "harvey's", "wendy's", "burger king",
         "taco bell", "popeyes", "kfc", "chipotle", "pizza pizza", "domino's", "restaurant",
         "cafe", "coffee", "pizza"),
        "Dining",
        None,
    ),
    (
        ("loblaws", "no frills", "metro", "sobeys", "food basics", "freshco", "zehrs",
         "fortinos", "farm boy", "longo's", "t&t", "superstore", "whole foods", "safeway",
         "iga", "foodland", "valu-mart"),
        "Groceries",
        None,
    ),
    (
        ("presto", "ttc", "go transit", "oc transpo", "via rail", "translink", "uber", "lyft"),
        "Transit",
        None,
    ),
    (
        ("petro-canada", "petro canada", "esso", "shell", "ultramar", "pioneer", "parking",
         "impark", "green p"),
        "Car",
        None,
    ),
    (
        ("netflix", "spotify", "disney plus", "disney+", "crave", "apple.com/bill",
         "amazon prime", "youtube premium", "google one", "icloud", "patreon", "dropbox"),
        "Subscriptions",
        OUT,
    ),
    (
        ("rogers", "bell", "telus", "fido", "koodo", "virgin plus", "freedom mobile",
         "public mobile", "chatr", "teksavvy", "shaw"),
        "Phone & internet",
        None,
    ),
    (("hydro", "enbridge", "alectra", "reliance"), "Utilities", None),
    (
        ("shoppers drug mart", "rexall", "pharmacy", "pharma", "dental", "physio"),
        "Health",
        None,
    ),
    (("barber", "salon", "sephora"), "Personal care", None),
    (
        ("cineplex", "ticketmaster", "steam", "playstation", "nintendo", "xbox"),
        "Entertainment",
        None,
    ),
    (
        ("air canada", "westjet", "porter", "airbnb", "expedia", "booking.com", "hotel",
         "marriott", "hilton"),
        "Travel",
        None,
    ),
    (("university", "college", "tuition", "coursera"), "Education", None),
    (("canadahelps", "donation"), "Gifts & donations", None),
    (
        ("amazon", "amzn", "best buy", "canadian tire", "walmart", "winners", "ikea",
         "dollarama", "indigo", "staples", "sport chek", "uniqlo"),
        "Shopping",
        None,
    ),
]  # fmt: skip


# Names of banks, as they appear in the text of a row.
BANK_NAMES = (
    "bmo|bank of montreal|cibc|rbc|royal bank|td|scotiabank|tangerine|national bank|desjardins|"
    "simplii|eq bank|wealthsimple|questrade"
)
# "Wealthsimple Cash Transfer", "Transfer to savings": a bank's own words for money moved to or
# from one of your accounts somewhere else, and not a fee for moving it.
OWN_TRANSFER = re.compile(
    r"^(?!.*\b(?:fees?|charge|interest|refund|rebate|bonus)\b).*"
    rf"(?:\b(?:{BANK_NAMES})\b.*\btransfer\b"
    rf"|\btransfer\b.*\b(?:to|from)\b.*\b(?:{BANK_NAMES}|chequing|checking|savings|tfsa|rrsp|fhsa)\b)"
)


def _keyword_pattern(keywords):
    alternatives = "|".join(re.escape(keyword) for keyword in keywords)
    return re.compile(rf"(?<![\w&'+])(?:{alternatives})(?![\w&'+])")


# The kind a rule's category must still have, by direction; spending otherwise.
EXPECTED = {IN: CategoryKind.INCOME, MOVE: CategoryKind.TRANSFER}
COMPILED_RULES = [(OWN_TRANSFER, "Transfer", MOVE)] + [
    (_keyword_pattern(keywords), name, direction) for keywords, name, direction in DEFAULT_RULES
]


@dataclass(frozen=True)
class Suggestion:
    category: Category
    source: str
    confidence: Decimal

    @property
    def is_low_confidence(self):
        return self.confidence < LOW_CONFIDENCE


class Categorizer:
    """Loads one user's rules and categories once, then suggests a category per row."""

    def __init__(self, user):
        self.learned = {
            rule.merchant_key: rule.category
            for rule in MerchantRule.objects.filter(
                user=user, category__archived=False
            ).select_related("category")
        }
        # Longest first, so the most specific partial match wins.
        self.partial_keys = sorted(
            (key for key in self.learned if len(key) >= MIN_PARTIAL_KEY), key=len, reverse=True
        )
        self.by_name = {
            category.name.casefold(): category
            for category in Category.objects.for_user(user).active()
        }

    def suggest(self, merchant_name, amount):
        """A Suggestion, or None when no rule knows this merchant."""
        return self.exact(merchant_name) or self.inexact(merchant_name, amount)

    def exact(self, merchant_name):
        """The learned rule for this exact merchant, or None."""
        key = merchant_key(merchant_name)
        if key in self.learned:
            return Suggestion(self.learned[key], CategorySource.LEARNED, EXACT)
        return None

    def inexact(self, merchant_name, amount):
        """A learned rule for a similar name, else a built-in keyword rule, or None."""
        key = merchant_key(merchant_name)
        if not key:
            return None
        for rule_key in self.partial_keys:
            if key.startswith(rule_key + " ") or rule_key.startswith(key + " "):
                return Suggestion(self.learned[rule_key], CategorySource.LEARNED, PARTIAL)
        return self.default_rule(key, amount)

    def default_rule(self, key, amount):
        direction = IN if amount > 0 else OUT
        for pattern, name, wanted in COMPILED_RULES:
            if wanted not in (None, MOVE, direction) or not pattern.search(key):
                continue
            expected = EXPECTED.get(wanted, CategoryKind.EXPENSE)
            category = self.default_category(name, expected)
            if category is not None:
                return Suggestion(category, CategorySource.RULE, DEFAULT)
        return None

    def default_category(self, name, kind):
        """The user's active category with a default category's name, if it still has that
        default's kind (renamed, archived or changed categories are left alone)."""
        category = self.by_name.get(name.casefold())
        return category if category is not None and category.kind == kind else None
