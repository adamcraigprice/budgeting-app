"""The daily cron's insights job (registered in InsightsConfig.ready())."""

from apps.core.cron import register
from apps.core.timebudget import TimeBudget

from . import checkins


# Not atomic: the AI call happens outside any transaction; the check-in and the settings row
# are written together at the end.
@register("weekly_checkin", atomic=False)
def weekly_checkin(user, budget):
    """Writes the user's check-in for the week just ended, the first run on or after Monday."""
    checkins.generate(
        user,
        checkins.today_local(),
        TimeBudget(min(checkins.CRON_SECONDS, budget.remaining())),
    )
