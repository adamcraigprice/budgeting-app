"""Which accounts a statement would bring up to date, and exactly what to download.

Two kinds of account depend on statements: one whose bank Plaid can't read right now (it stopped
updating, or needs a reconnect), and one the user keeps up by importing. For each, `through` is
the last day the app knows about, from the last import or Plaid's last update. An account is
behind once that's too long ago for its kind."""

import re
from dataclasses import dataclass
from datetime import date, timedelta

from django.utils import timezone

from apps.banking.models import INVESTMENT_GROUPS, Account
from apps.plaid_sync.models import PlaidItem, needs_reconnect, not_updating

from .models import BatchKind, BatchStatus, ImportBatch

# A bank Plaid normally reads every day, against a statement that comes once a month.
STUCK_DAYS = 3
IMPORT_DAYS = 35
# Purchases can post a few days late, so a download starts a little early: rows that are already
# there start unticked on the review.
OVERLAP_DAYS = 3

STUCK, RECONNECT, IMPORTS = "stuck", "reconnect", "imports"


@dataclass
class Steps:
    """How to get a file out of one bank's website, from the bank's own help pages."""

    bank: str
    pattern: re.Pattern
    text: str
    pick: str
    url: str = ""


BANK_STEPS = (
    Steps(
        "BMO",
        re.compile(r"\b(?:BMO|Bank of Montreal)\b", re.IGNORECASE),
        "Open the account in online banking and choose Download. It covers bank accounts and "
        "Mastercards; for a line of credit or a loan, use its PDF statement.",
        "the Quicken file",
        "https://bmo.com/olbb/help-centre/en/my-accounts/bank-account/account-details.html",
    ),
    Steps(
        "CIBC",
        re.compile(r"\bCIBC\b", re.IGNORECASE),
        "Open the account in online banking, then More, Download Transactions.",
        "Quicken (QFX) or CSV",
        "https://www.cibc.com/ca/how-to-bank/balances.html",
    ),
    Steps(
        "Tangerine",
        re.compile(r"\bTangerine\b", re.IGNORECASE),
        "On the website (not the app), open the account and choose Download Transactions.",
        "Quicken (QFX) or CSV",
        "https://www.tangerine.ca/en/faq/how-do-i-download-transactions",
    ),
)
ANY_BANK = Steps(
    "",
    re.compile(""),
    "On your bank's website, open the account and look for Download or Export transactions.",
    "OFX, QFX or Quicken if it's offered, otherwise CSV. A PDF statement works too",
)


def steps_for(bank):
    return next((steps for steps in BANK_STEPS if steps.pattern.search(bank or "")), ANY_BANK)


@dataclass
class Coverage:
    account: Account
    reason: str
    through: date | None  # the last day the app knows about; None when it knows none
    today: date

    @property
    def days(self):
        return (self.today - self.through).days if self.through else None

    @property
    def is_behind(self):
        if self.through is None:
            return True
        return self.days > (IMPORT_DAYS if self.reason == IMPORTS else STUCK_DAYS)

    @property
    def download_from(self):
        return self.through - timedelta(days=OVERLAP_DAYS) if self.through else None

    @property
    def bank(self):
        item = self.account.plaid_item
        return self.account.institution_name or (item.institution_name if item else "")

    @property
    def steps(self):
        return steps_for(self.bank)


def coverage(user, today):
    """A Coverage for every account that depends on statements, the ones behind first and the
    longest behind at the top."""
    accounts = [
        account
        for account in Account.objects.for_user(user)
        .filter(archived=False)
        .select_related("plaid_item")
        if account.group not in INVESTMENT_GROUPS
    ]
    broken = {
        item.pk: item
        for item in PlaidItem.objects.for_user(user).filter(needs_reconnect() | not_updating())
    }
    imported = {}
    for account_id, covers_to, last in (
        ImportBatch.objects.for_user(user)
        .filter(status=BatchStatus.COMMITTED, kind=BatchKind.TRANSACTIONS)
        .values_list("account_id", "covers_to", "last_date")
    ):
        end = max(filter(None, (covers_to, last, imported.get(account_id))), default=None)
        imported[account_id] = end
    found = []
    for account in accounts:
        known = [imported.get(account.pk)]
        if item := broken.get(account.plaid_item_id):
            # A consent that expires soon still syncs.
            if item.reconnect_reason not in ("", "expiring"):
                reason = RECONNECT
            elif item.is_not_updating:
                reason = STUCK
            else:
                continue
            if item.plaid_updated_at:
                known.append(timezone.localtime(item.plaid_updated_at).date())
        elif account.plaid_item_id is None and account.pk in imported:
            reason = IMPORTS
        else:
            continue
        through = max((day for day in known if day), default=None)
        found.append(Coverage(account, reason, through and min(through, today), today))
    found.sort(key=lambda each: (not each.is_behind, each.through or date.min))
    return found


def behind(user, today):
    return [each for each in coverage(user, today) if each.is_behind]


def still_behind(user, items, today):
    """The banks in `items` (that Plaid isn't updating) a statement would still help: every page
    asks for one until the imports have caught up. A bank whose accounts aren't in the coverage,
    or whose investments are stuck too, stays: a bank statement can't settle those.

    Each one's `behind_since` is the day Home and Import give, imports counted, or Plaid's own
    last update when no account of that bank is behind."""
    if not items:
        return []
    covered, since = set(), {}
    for each in coverage(user, today):  # the longest behind first
        item = each.account.plaid_item_id
        covered.add(item)
        if each.is_behind:
            since.setdefault(item, each.through)
    found = []
    for item in items:
        if item.pk in since:
            item.behind_since = since[item.pk]
        elif item.investments_not_updating or item.pk not in covered:
            last = item.plaid_updated_at
            if item.investments_not_updating:
                last = item.investments_updated_at
            item.behind_since = last and timezone.localtime(last).date()
        else:
            continue
        found.append(item)
    return found
