"""Daily cron jobs for budgets (registered in BudgetsConfig.ready())."""

from apps.core.audit import Actor
from apps.core.cron import register

from . import rollover


@register("settle_rollovers")
def settle_rollovers(user, budget):
    """Settles each closed period of the user's rollover budgets, and re-settles the ones whose
    transactions changed since. A few rows per budget, so well inside the time budget; anything
    left waits for the next run (it's idempotent)."""
    rollover.settle(Actor.system(), user)
