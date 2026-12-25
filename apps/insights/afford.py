"""Can I afford it? What's safe to spend now, and whether one purchase fits, from the figures Home
already shows: safe to spend today (`rollover.today_for`), what's left of this month's budgets
(`summary.overview`), and the bills due before the next pay (`today.coming_up`), against cash less
credit cards (`runway.funds`). Python writes the answer in words, so the assistant only passes it
on. Everything is Decimal."""

from dataclasses import dataclass
from datetime import date

from apps.budgets import rollover, summary
from apps.budgets.periods import Period, Span
from apps.core.templatetags.money import signed_money as _money
from apps.planning import recurring, runway

from .today import ComingUp, _day, _on, brief, coming_up


@dataclass
class Afford:
    today: date
    safe: rollover.Today
    month: summary.Overview
    coming: ComingUp
    funds: runway.Funds

    @property
    def has_budgets(self):
        return bool(self.month.rows)

    @property
    def has_cash(self):
        return bool(self.funds.cash)

    @property
    def until(self):
        """The last day today's pace is good for: the week's Sunday, or the month's end when
        that's sooner (the budgets start over)."""
        return min(Span.containing(Period.WEEKLY, self.today).end, self.month.span.end)

    @property
    def safe_until(self):
        """Safe to spend from today to `until`, at today's pace."""
        return self.safe.total_per_day * ((self.until - self.today).days + 1)

    @property
    def spare(self):
        """What's left of the month's budgets once goals and sinking funds have what they still
        need this month."""
        return self.month.total_remaining - self.safe.funds_this_month

    @property
    def cash_after_bills(self):
        """Cash less credit cards, and less the bills due before the next pay."""
        return self.funds.liquid - self.coming.due

    def summary(self):
        """What's safe to spend, in sentences: today's figure first, then Home's own words."""
        headline, rest = brief(self.today, self.safe, self.month, self.coming)
        if not self.has_budgets:
            return " ".join(
                ["No budgets yet, so there's no safe-to-spend figure.", headline, *rest]
            )
        today = self.safe.total_per_day
        said = f"{_money(today)} is safe to spend today"
        if self.until > self.today:
            said += f", {_money(self.safe_until)} in all through {_day(self.until, self.today)}"
        lines = [f"{said}."]
        if today:
            headline = ""  # "You can spend about ... today": said
        elif self.safe.budgets_per_day:
            lines.append(
                f"Your budgets leave {_money(self.safe.budgets_per_day)} a day, but your goals and "
                f"sinking funds still need {_money(self.safe.funds_per_day)} a day this month."
            )
        return " ".join(line for line in [*lines, headline, *rest] if line)

    def verdict(self, price):
        """Whether `price` fits now, in sentences: yes or no against the cash and the month's
        budgets first, then what the cash would be after it."""
        if self.has_cash and price > self.cash_after_bills:
            return f"No, not right now. {self._cash(price)}"
        return " ".join(part for part in (self._budgets(price), self._cash(price)) if part)

    def _budgets(self, price):
        if not self.has_budgets:
            return (
                "" if self.has_cash else "There are no budgets or bank balances to check against."
            )
        cost, today = _money(price), self.safe.total_per_day
        if price <= today:
            return f"Yes: {cost} is within the {_money(today)} that's safe to spend today."
        if price <= self.spare:
            saving = " after your goals and sinking funds" if self.safe.funds_this_month else ""
            return (
                f"Yes, but it's more than the {_money(today)} that's safe to spend today. It would "
                f"leave {_money(self.spare - price)} of this month's budgets{saving}."
            )
        left = self.month.total_remaining
        safe = f"{_money(today)} is safe to spend today"
        if left < 0:
            return (
                f"Not within this month's budgets: {safe}, you're already {_money(-left)} over, "
                f"and {cost} more would make it {_money(price - left)}."
            )
        if price > left:
            return (
                f"Not within this month's budgets: {safe} and {_money(left)} is left for the "
                f"month, so {cost} would put you {_money(price - left)} over."
            )
        return (
            f"Only by saving less: {safe}. {_money(left)} is left in this month's budgets, and "
            f"your goals and sinking funds still need {_money(self.safe.funds_this_month)}."
        )

    def _cash(self, price):
        if not self.has_cash:
            return ""
        text = f"You have {_money(self.funds.liquid)} in cash"
        if self.funds.cards_owed:
            text += " after what you owe on credit cards"
        pay = self.coming.next_pay
        if self.coming.due:
            before = "before your next pay" if pay else "in the next two weeks"
            text += f", and {_money(self.coming.due)} of bills due {before}"
        left = self.cash_after_bills - price
        if left >= 0:
            text += f": {_money(left)} would be left."
        else:
            text += f": you'd be {_money(-left)} short."
        if pay:
            text += f" {_money(pay.amount)} comes in {_on(pay.date, self.today)}."
        return text


def now(user, today):
    """Everything a "can I afford it" needs, as of `today`."""
    return Afford(
        today,
        rollover.today_for(user, today),
        summary.overview(user, Span.containing(Period.MONTHLY, today)),
        coming_up(user, today, recurring.audit(user, today)),
        runway.funds(user, today),
    )
