"""Home's "Needs you" list: everything waiting on the user, each a line with one action. Every
line comes from the service that owns it (no figure is recomputed here) and only from
`user`'s own rows."""

from collections import defaultdict
from dataclasses import dataclass

from django.urls import reverse
from django.utils.text import get_text_list

from apps.ai import proposals, suggestions
from apps.imports import coverage
from apps.imports.models import BatchStatus, ImportGroup
from apps.planning import contributions
from apps.transactions import transfers
from apps.transactions.forms import UNCATEGORIZED
from apps.transactions.models import Transaction

from . import cards, checkins
from .models import CardKind

# Insight cards that say what a "Needs you" line already says: Home's top cards skip them.
COVERED_KINDS = frozenset({CardKind.RECONNECT, CardKind.ROOM})

LOST_ACCESS = frozenset({"revoked", "expired"})  # can't sync at all until reconnected
ROOM_STYLES = {contributions.OVER: "error", contributions.NOTICE: "warning"}


@dataclass
class Need:
    key: str  # what kind of thing waits: "reconnect", "imports", "proposals", ...
    text: str
    url: str
    action: str
    style: str = ""  # "error" or "warning" for the ones that can't wait


def _count(count, one, many):
    return f"{count} {one if count == 1 else many}"


def _reconnects(user, today):
    return [
        Need(
            "reconnect",
            card.text,
            card.url,
            card.link_label,
            "error" if card.figures["reason"] in LOST_ACCESS else "warning",
        )
        for card in cards.reconnect_cards(user, today)
    ]


def _imports(user):
    waiting = list(
        ImportGroup.objects.for_user(user).filter(batches__status=BatchStatus.PARSED).distinct()
    )
    if not waiting:
        return []
    url = waiting[0].get_absolute_url() if len(waiting) == 1 else reverse("import_list")
    text = _count(len(waiting), "import is", "imports are") + " waiting for your review."
    return [Need("imports", text, url, "Review")]


def _behind(user, today):
    """Accounts whose bank Plaid can't read, or that are kept up by importing and are due a
    statement. The ones that need a reconnect have their own line."""
    groups = defaultdict(list)
    for each in coverage.behind(user, today):
        if each.reason != coverage.RECONNECT:
            groups[each.reason, each.bank if each.reason == coverage.STUCK else ""].append(each)
    found = []
    for (reason, bank), accounts in groups.items():
        names = get_text_list([str(each.account) for each in accounts], "and")
        since = f" since {_day(accounts[0].through)}" if accounts[0].through else ""
        if reason == coverage.STUCK:
            text = f"{bank or names} hasn't updated{since}. A statement brings {names} up to date."
        else:
            text = f"{names} {'is' if len(accounts) == 1 else 'are'} due a new statement"
            text += f": nothing{since}." if since else "."
        url = reverse("import_upload") + "#catch-up"
        found.append(Need("behind", text, url, "Import a statement", "warning"))
    return found


def _day(day):
    return f"{day:%b} {day.day}"


def _transfers(possible):
    """Money that looks moved between the user's own accounts (`transfers.possible`), still
    counted as spending and income. Works with the AI off."""
    if not possible:
        return []
    text = _count(len(possible), "amount looks", "amounts look")
    text += " moved between your own accounts."
    return [Need("transfers", text, reverse("transfer_list"), "Review")]


def _uncategorized(user, possible):
    """Transactions with no category, as many as the list behind the button shows. Left out when
    each of them is already asked about above: as a possible transfer, or a suggestion."""
    rows = Transaction.objects.for_user(user).filter(category=None)
    waiting = set(rows.values_list("pk", flat=True))
    asked = {pk for pair in possible for pk in pair.ids}
    if waiting - asked and suggestions.is_ready(user):
        asked |= set(suggestions.pending(user).values_list("transaction", flat=True))
    if not waiting - asked:
        return []
    text = _count(len(waiting), "transaction needs", "transactions need") + " a category."
    url = f"{reverse('transaction_list')}?category={UNCATEGORIZED}"
    return [Need("uncategorized", text, url, f"Sort {'it' if len(waiting) == 1 else 'them'}")]


def _ai(user):
    """Proposals and suggestions waiting, with AI on. A proposal left for EXPIRY_DAYS is about
    to be marked expired (`proposals.expire_stale`), so it doesn't count."""
    if not suggestions.is_ready(user):
        return []
    found = []
    proposed = proposals.waiting(user).count()
    if proposed:
        text = _count(proposed, "proposed change is", "proposed changes are")
        found.append(
            Need("proposals", f"{text} waiting for your OK.", reverse("ai_proposals"), "Review")
        )
    suggested = suggestions.pending_count(user)
    if suggested:
        text = _count(suggested, "category suggestion", "category suggestions")
        url = reverse("ai_suggestions")
        found.append(Need("suggestions", f"{text} to accept or dismiss.", url, "Review"))
    return found


def _checkin(user):
    checkin = checkins.latest_unread(user)
    if checkin is None:
        return []
    if checkin.is_monthly:
        text = f"Your {checkin.label} is ready."
    else:
        text = f"Your weekly check-in is ready: {checkin.label}."
    return [Need("checkin", text, checkin.get_absolute_url(), "Read it")]


def _room(warnings):
    url = reverse("contribution_room")
    return [
        Need(
            "room",
            f"{section.label}: {warning.text}",
            url,
            "See room",
            ROOM_STYLES.get(warning.level, ""),
        )
        for section, warning in warnings
    ]


def _subscriptions(audit):
    detected = len(audit.detected_subscriptions)
    if not detected:
        return []
    text = _count(detected, "subscription", "subscriptions") + " detected, not yet confirmed."
    return [Need("subscriptions", text, reverse("recurring") + "#detected", "Review")]


def needs(user, today, *, audit, warnings):
    """Every line, most pressing first. `audit` is `recurring.audit` and `warnings` the
    contribution room book's, which the page already holds."""
    possible = transfers.possible(user)
    return [
        *_reconnects(user, today),
        *_behind(user, today),
        *_imports(user),
        *_transfers(possible),
        *_ai(user),
        *_uncategorized(user, possible),
        *_checkin(user),
        *_room(warnings),
        *_subscriptions(audit),
    ]


def top_cards(insights):
    """Home's insight cards: the top few that "Needs you" doesn't already cover."""
    return [c for c in insights.cards if c.kind not in COVERED_KINDS][: cards.DASHBOARD_CARDS]
