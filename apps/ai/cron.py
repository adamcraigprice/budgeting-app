"""The daily cron's AI job (registered in AiConfig.ready())."""

from apps.core.cron import register
from apps.core.timebudget import TimeBudget

from . import suggestions

# One user's AI suggestions may use at most this much of the daily run, so a long queue
# doesn't keep other users' jobs waiting; the rest resumes tomorrow or on a page load.
CRON_SECONDS = 60


# Not atomic: each batch commits what the AI answered, so a run cut short keeps it.
@register("ai_suggestions", atomic=False)
def ai_suggestions(user, budget):
    """Works through the user's queued rows (import rows waiting for review, then saved
    transactions) while AI is on and the budget lasts."""
    suggestions.run(user, TimeBudget(min(CRON_SECONDS, budget.remaining())))
