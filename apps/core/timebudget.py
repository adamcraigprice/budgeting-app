"""How long a request may keep working. Slow work (the daily cron, syncs) checks it between steps
and stops while time is left, so it finishes well inside Vercel's 300-second limit; whatever is
left over resumes on the next trigger."""

import time


class TimeBudget:
    def __init__(self, seconds, clock=time.monotonic):
        self.seconds = seconds
        self._clock = clock
        self._started = clock()

    def elapsed(self):
        return self._clock() - self._started

    def remaining(self):
        return max(0.0, self.seconds - self.elapsed())

    def expired(self):
        return self.remaining() <= 0
