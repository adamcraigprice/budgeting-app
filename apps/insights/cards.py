"""Rule-based insight cards, computed in Python on every page load from numbers the other pages
already work out (budgets, trends, recurring charges, funds and goals, contribution room, Plaid
items). Nothing about a card is stored except a dismissal (`InsightCard`: kind and period key),
which hides it for as long as its key comes up.

Thresholds are code constants, not settings (decisions.md, "Proactive insights and weekly
check-ins"). Each card carries `figures`: what a check-in's AI may see of it, category names and
amounts as text only, never a merchant's, fund's, goal's, account's or institution's name."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from apps.ai.words import per
from apps.budgets import funds as budget_funds
from apps.budgets import summary as budget_summary
from apps.budgets.models import FundKind
from apps.budgets.periods import Period, Span
from apps.core import crypto, dates
from apps.core import services as core_services
from apps.core.money import Currency
from apps.plaid_sync.models import PlaidItem, needs_reconnect
from apps.planning import contributions, recurring
from apps.planning.schedule import Frequency

from . import trends
from .charts import OTHER_NAME, ZERO
from .models import CardKind, InsightCard

# (a) A budget is on pace to overspend when spending so far, carried on at the same daily rate,
# passes the budget by the period's end, and at least this share of it is already spent.
PACE_MIN_SHARE = Decimal("0.5")
# (b) A category this month against all of last month: up by both of these.
CATEGORY_UP_SHARE = Decimal("25")
CATEGORY_UP_DOLLARS = Decimal("50")
# (d) A recurring charge is new when it became regular (its 3rd charge, 2nd for yearly) this
# many days ago or less; a price increase counts while its latest charge is this recent.
NEW_RECURRING_DAYS = 31
PRICE_INCREASE_DAYS = 31
# (g) Good news: this many no-spend days in a row up to yesterday, or a savings rate up by at
# least this many points last month on the month before.
NO_SPEND_STREAK = 3
STREAK_LOOKBACK_DAYS = 90
SAVINGS_UP_POINTS = Decimal("1.0")

# Severity: the dashboard shows the highest first.
ALERT, WARNING, NOTE, GOOD = 3, 2, 1, 0
STYLES = {ALERT: "error", WARNING: "warning", NOTE: "", GOOD: "success"}
DASHBOARD_CARDS = 3

REF_PURPOSE = "insights.card"

# The question each kind of card offers to ask. A category's name is the only thing of the
# user's that goes in: no merchant, fund, goal, account or institution.
QUESTIONS = {
    CardKind.BUDGET_PACE: "Why is {category} so high this month, and what could I change?",
    CardKind.CATEGORY_UP: "What's behind my {category} spending this month?",
    CardKind.PROJECTION: "What's pushing this month over my plan?",
    CardKind.RECURRING: "Which subscriptions are new or went up, and what do they cost a year?",
    CardKind.GOAL_BEHIND: "What would it take to catch up on my goals?",
    CardKind.ROOM: "How much contribution room do I have left?",
}


def _dollars(amount):
    return f"${amount:,.2f}"


def _ref(text):
    """A short keyed hash for a period key, so a merchant's or category's name isn't stored."""
    return crypto.blind_index(text.casefold(), REF_PURPOSE)[:16]


def _plural(count, word):
    return f"{count} {word}{'' if count == 1 else 's'}"


@dataclass
class Card:
    kind: str
    key: str  # the period key a dismissal stores
    severity: int
    title: str
    text: str
    url: str = ""
    link_label: str = ""
    figures: dict = field(default_factory=dict)

    @property
    def style(self):
        return STYLES[self.severity]

    @property
    def good(self):
        return self.severity == GOOD

    @property
    def question(self):
        """What Ask about this asks the assistant, or "" for a card with nothing to ask."""
        if "mostly_outside_plan" in self.figures:
            return "What am I spending on this month that has no budget?"
        return QUESTIONS.get(self.kind, "").format(category=self.figures.get("category", ""))

    def as_dict(self):
        """What a check-in keeps of the card (shown to the user only)."""
        return {"kind": self.kind, "severity": self.severity, "title": self.title}

    def for_ai(self):
        """What a check-in's AI may see of the card: its kind and figures."""
        return {"kind": self.kind, **self.figures}


# (a) Budgets on pace to overspend


def budget_figures(row):
    """What a budget can spend in the period, and what earlier periods carried into that, as
    text: cards, check-ins and summaries keep these. `budget_set` is the amount the user set,
    for the AI (`prompt_data`), when something was carried in."""
    figures = {"budget": str(row.available)}
    if row.carry_note:
        figures |= {"budget_set": str(row.amount), "budget_note": row.carry_note}
    return figures


def budget_cards(user, today):
    cards = []
    for period in (Period.WEEKLY, Period.MONTHLY):
        span = Span.containing(period, today)
        elapsed = (today - span.start).days + 1
        days_left = (span.end - today).days
        for row in budget_summary.overview(user, span).rows:
            if row.budget.period != period or row.amount <= 0:
                continue
            name = row.budget.category.name
            left = f" with {_plural(days_left, 'day')} left" if days_left else ""
            figures = {
                "category": name,
                "period": period,
                **budget_figures(row),
                "spent": str(row.spent),
                "days_left": days_left,
            }
            budget = _dollars(row.available) + (f" ({row.carry_note})" if row.carry_note else "")
            url = f"{reverse('budget_list')}?view={period}"
            key = f"{span.start.isoformat()}:{row.budget.pk}"
            if row.over:
                cards.append(
                    Card(
                        CardKind.BUDGET_PACE,
                        key,
                        ALERT,
                        f"{name} is over budget",
                        f"{name}: {_dollars(row.spent)} of {budget}, "
                        f"{_dollars(row.over_by)} over{left}.",
                        url,
                        "See budgets",
                        {**figures, "over_by": str(row.over_by)},
                    )
                )
                continue
            pace = (row.spent * span.days / elapsed).quantize(Decimal("0.01"))
            if days_left and pace > row.available and row.spent >= row.available * PACE_MIN_SHARE:
                cards.append(
                    Card(
                        CardKind.BUDGET_PACE,
                        key,
                        WARNING,
                        f"{name} is on pace to go over",
                        f"{name}: {_dollars(row.spent)} of {budget}{left}. At "
                        f"this pace it ends near {_dollars(pace)}.",
                        url,
                        "See budgets",
                        {**figures, "pace": str(pace)},
                    )
                )
    return cards


# (b) A category up on last month


def category_cards(user, today):
    month = Span.containing(Period.MONTHLY, today)
    cards = []
    changes = trends.month_over_month(user, month)
    if not changes.comparable:
        return cards
    for row in changes.rows:
        if row.name == OTHER_NAME or row.last_month <= 0:
            continue
        if row.change >= CATEGORY_UP_DOLLARS and row.change_share >= CATEGORY_UP_SHARE:
            cards.append(
                Card(
                    CardKind.CATEGORY_UP,
                    f"{month.start:%Y-%m}:{_ref(row.name)}",
                    NOTE,
                    f"{row.name} is up on last month",
                    f"{row.name}: {_dollars(row.this_month)} so far this month, "
                    f"{_dollars(row.change)} ({row.change_share}%) more than all of "
                    f"{month.previous().start:%B} ({_dollars(row.last_month)}).",
                    reverse("trends"),
                    "See trends",
                    {
                        "category": row.name,
                        "this_month": str(row.this_month),
                        "last_month": str(row.last_month),
                        "change": str(row.change),
                        "change_percent": str(row.change_share),
                    },
                )
            )
    return cards


# (c) The month-end projection over the plan


def _pace_leaves_out(projection):
    """(a sentence, its figure) on the one-offs the pace leaves out (decisions.md, "One-off
    expenses left out of forecasts"), or nothing."""
    left_out = projection.one_offs
    if not (projection.days_left and left_out) or left_out.include:
        return "", {}
    return (
        f" The pace leaves out {_dollars(left_out.amount)} of one-off spending.",
        {"pace_leaves_out_one_offs": str(left_out.amount)},
    )


def _mostly_unplanned_card(month, projection):
    """In place of "over plan" when the plan leaves out most of what's spent."""
    total = _dollars(projection.total)
    note, left_out = _pace_leaves_out(projection)
    if projection.ready and projection.days_left:
        whole = f"the {total} this month is heading for"
    elif projection.bills:
        whole = f"this month's {total}, with the bills still due"
    else:
        whole = f"this month's {total}"
    return Card(
        CardKind.PROJECTION,
        f"{month.start:%Y-%m}",
        NOTE,
        "Most of this month isn't in your plan",
        f"Your plan covers {_dollars(projection.planned)} of {whole}: "
        f"{projection.budgeted_words}.{note}",
        reverse("budget_create"),
        "Add budgets",
        {
            "projected": str(projection.total),
            "planned": str(projection.planned),
            "mostly_outside_plan": True,
            "spent_with_no_budget_or_planned_bill": str(projection.unplanned),
            **left_out,
        },
    )


def projection_cards(user, today, projection=None):
    month = Span.containing(Period.MONTHLY, today)
    projection = projection or trends.projection(user, month, today)
    if not (projection.is_current and projection.over_plan):
        return []
    if projection.mostly_unplanned:
        return [_mostly_unplanned_card(month, projection)]
    if projection.ready:
        text = f"On pace to spend {_dollars(projection.total)} this month, "
    else:  # no pace yet, but what's spent and due already passes the plan
        what = "Your spending and the bills still due come to"
        text = f"{what if projection.bills else "You've spent"} {_dollars(projection.total)} "
        text += "this month, "
    text += (
        f"{_dollars(projection.plan_difference)} over your plan's {_dollars(projection.planned)}."
    )
    figures = {
        "projected": str(projection.total),
        "planned": str(projection.planned),
        "over_by": str(projection.plan_difference),
    }
    note, left_out = _pace_leaves_out(projection)
    text += note
    figures.update(left_out)
    return [
        Card(
            CardKind.PROJECTION,
            f"{month.start:%Y-%m}",
            WARNING,
            "This month is heading over plan",
            text,
            reverse("trends"),
            "See the projection",
            figures,
        )
    ]


# (d) New recurring charges and price increases


def _price(amount, currency):
    return _dollars(amount) + ("" if currency == Currency.CAD else f" {currency}")


def _became_regular(candidate):
    need = (
        recurring.MIN_YEARLY_CHARGES
        if candidate.frequency == Frequency.YEARLY
        else recurring.MIN_CHARGES
    )
    return candidate.charges[need - 1].date


def recurring_cards(user, today, audit=None):
    audit = audit or recurring.audit(user, today)
    month = f"{today:%Y-%m}"
    url = reverse("recurring")
    cards = []
    increases = [
        (item.expense.label, item.price_change, item.last_charge, True) for item in audit.items
    ]
    for candidate in audit.candidates:  # guesses until they're confirmed, and said as guesses
        increases.append((candidate.merchant_name, candidate.price_change, candidate.latest, False))
        if (today - _became_regular(candidate)).days > NEW_RECURRING_DAYS:
            continue
        cards.append(
            Card(
                CardKind.RECURRING,
                f"{month}:new:{_ref(candidate.merchant_key)}",
                NOTE,
                "Looks like a regular charge",
                f"{candidate.merchant_name}: about {per(candidate.amount, candidate.frequency)}. "
                "If it's a bill, confirm it to plan for it. If not, dismiss it.",
                url,
                "See recurring charges",
                {
                    "change": "new",
                    "amount": str(candidate.amount),
                    "frequency": candidate.frequency,
                    "subscription": candidate.is_subscription,
                    "confirmed": False,
                },
            )
        )
    for name, change, last, confirmed in increases:
        if change is None or not change.is_increase or last is None:
            continue
        if (today - last.date).days > PRICE_INCREASE_DAYS:
            continue
        cards.append(
            Card(
                CardKind.RECURRING,
                f"{month}:price:{_ref(last.transaction.merchant_key or name)}",
                WARNING,
                "A price went up" if confirmed else "A price may have gone up",
                f"{name}{'' if confirmed else ', which looks like a regular charge,'} went up "
                f"from {_price(change.was, change.currency)} to "
                f"{_price(change.now, change.currency)}.",
                url,
                "See recurring charges",
                {
                    "change": "price_increase",
                    "was": str(change.was),
                    "now": str(change.now),
                    "currency": change.currency,
                    "confirmed": confirmed,
                },
            )
        )
    return cards


# (e) Goals and sinking funds behind


def fund_cards(user, today, book=None):
    book = book or budget_funds.Book(user, today)
    cards = []
    for status in book.active:
        if not status.counts or status.state != budget_funds.State.BEHIND:
            continue
        fund = status.fund
        cards.append(
            Card(
                CardKind.GOAL_BEHIND,
                f"{today:%Y-%m}:{fund.pk}",
                WARNING,
                f"{fund.name} is behind",
                f"{fund.name} is {_dollars(status.behind_by)} behind. Put by "
                f"{_dollars(status.per_month)} a month to reach {_dollars(status.target)} by "
                f"{dates.full(status.due)}.",
                fund.get_absolute_url(),
                "See the goal" if fund.kind == FundKind.GOAL else "See the fund",
                {
                    "type": fund.kind,
                    "behind_by": str(status.behind_by),
                    "per_month": str(status.per_month),
                    "target": str(status.target),
                    "saved": str(status.saved),
                },
            )
        )
    return cards


# (f) Contribution room over (or past the RRSP minimum)


def room_cards(user, today, warnings=None):
    if warnings is None:
        warnings = contributions.Book(user, today).warnings
    cards = []
    for section, warning in warnings:
        if warning.level not in (contributions.OVER, contributions.NOTICE):
            continue
        cards.append(
            Card(
                CardKind.ROOM,
                f"{today.year}:{section.kind}:{warning.level}",
                ALERT if warning.level == contributions.OVER else WARNING,
                f"{section.label} contribution room",
                warning.text,
                reverse("contribution_room"),
                "See contribution room",
                {"type": section.kind, "level": warning.level, "warning": warning.text},
            )
        )
    return cards


# (g) Good news


def no_spend_streak(user, today):
    """(days, first day) of the no-spend run that ends yesterday, counting only days since the
    user's first transaction."""
    rows = trends.expense_rows(user, today - timedelta(days=STREAK_LOOKBACK_DAYS), today)
    first = trends.first_transaction_date(user)
    if first is None:
        return 0, None
    out = defaultdict(lambda: ZERO)
    for row in rows.rows:
        out[row.day] += row.spent
    day, count = today - timedelta(days=1), 0
    while day >= first and out[day] <= 0 and count < STREAK_LOOKBACK_DAYS - 1:
        count += 1
        day -= timedelta(days=1)
    return count, day + timedelta(days=1)


def good_news_cards(user, today):
    cards = []
    count, start = no_spend_streak(user, today)
    if count >= NO_SPEND_STREAK:
        cards.append(
            Card(
                CardKind.GOOD_NEWS,
                f"streak:{start.isoformat()}",
                GOOD,
                f"{count} no-spend days in a row",
                f"No spending since {dates.month_day(start)}: {_plural(count, 'day')} in a row.",
                reverse("trends"),
                "See trends",
                {"news": "no_spend_streak", "days": count},
            )
        )
    last_month = Span.containing(Period.MONTHLY, today).previous()
    rates = trends.savings_rate(user, last_month)
    before, last = rates.rates[-2], rates.rates[-1]
    # Only a month that saved something: "up from -212%" to -111% is still spending more
    # than came in.
    if before is not None and last is not None and last > 0 and last - before >= SAVINGS_UP_POINTS:
        cards.append(
            Card(
                CardKind.GOOD_NEWS,
                f"savings:{last_month.start:%Y-%m}",
                GOOD,
                "Your savings rate went up",
                f"You saved {last}% of your income in {last_month.start:%B}, up from {before}% "
                f"in {last_month.previous().start:%B}.",
                reverse("trends"),
                "See trends",
                {
                    "news": "savings_rate_up",
                    "month": f"{last_month.start:%Y-%m}",
                    "rate_percent": str(last),
                    "month_before_percent": str(before),
                },
            )
        )
    return cards


# (h) Bank connections to reconnect

RECONNECT_TEXT = {
    "login_required": "needs you to sign in again before it can sync.",
    "revoked": "stopped sharing data. Reconnect it to keep syncing.",
    "expired": "consent has ended. Reconnect it to keep syncing.",
    "expiring": "consent ends soon. Reconnect it to keep syncing.",
}


def reconnect_cards(user, today):
    cards = []
    for item in PlaidItem.objects.for_user(user).filter(needs_reconnect()):
        reason = item.reconnect_reason or "expiring"
        cards.append(
            Card(
                CardKind.RECONNECT,
                f"{today:%Y-%m}:{item.pk}:{reason}",
                ALERT,
                f"Reconnect {item}",
                f"{item} {RECONNECT_TEXT[reason]}",
                reverse("plaid_reconnect", kwargs={"pk": item.pk}),
                "Reconnect",
                {"reason": reason},
            )
        )
    return cards


# All of them

KIND_ORDER = list(CardKind.values)


@dataclass
class Insights:
    cards: list  # shown, highest severity first
    dismissed: list

    @property
    def top(self):
        return self.cards[:DASHBOARD_CARDS]

    @property
    def more(self):
        return max(len(self.cards) - DASHBOARD_CARDS, 0)


def every_card(user, today, *, audit=None, book=None, warnings=None, projection=None):
    """Every card that applies today, dismissed or not, highest severity first. Callers that
    already hold the audit, funds book, room warnings or projection pass them in."""
    cards = [
        *reconnect_cards(user, today),
        *budget_cards(user, today),
        *projection_cards(user, today, projection),
        *room_cards(user, today, warnings),
        *fund_cards(user, today, book),
        *recurring_cards(user, today, audit),
        *category_cards(user, today),
        *good_news_cards(user, today),
    ]
    cards.sort(key=lambda c: (-c.severity, KIND_ORDER.index(c.kind), c.title.casefold()))
    return cards


def dismissed_keys(user):
    return set(InsightCard.objects.for_user(user).values_list("kind", "period_key"))


def insights_for(user, today=None, **known):
    today = today or timezone.localdate()
    hidden = dismissed_keys(user)
    shown, dismissed = [], []
    for card in every_card(user, today, **known):
        (dismissed if (card.kind, card.key) in hidden else shown).append(card)
    return Insights(shown, dismissed)


def find(user, kind, key, today=None):
    """Today's card of this kind and key for the user, or None."""
    today = today or timezone.localdate()
    return next(
        (c for c in every_card(user, today) if c.kind == kind and c.key == key),
        None,
    )


def dismiss(actor, card):
    """Hides the card for its period. Dismissing it twice is fine."""
    owner = actor.user
    if InsightCard.objects.filter(user=owner, kind=card.kind, period_key=card.key).exists():
        return None
    return core_services.create(
        actor,
        InsightCard,
        user=owner,
        kind=card.kind,
        period_key=card.key,
        dismissed_at=timezone.now(),
    )
