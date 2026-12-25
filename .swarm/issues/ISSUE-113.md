# ISSUE-113: "Needs you" hands me nine old monthly summaries one at a time, and hides this week's check-in behind them
Status: VERIFIED
Severity: S2
Area: Home, Needs you (check-ins)
Tester: 1, cycle 1
Rubric: 1, 2

## Persona and goal
The owner (or a friend the day after importing a year of statements) wants to clear "Needs you".

## Steps to reproduce
1. demo@example.com, after the daily job's first run: monthly summaries for March to November and the weekly check-in of Dec 14 to 20 are written.
2. Home, "Your November 2026 summary is ready", press "Read it". Go back to Home. Repeat.

## Expected, and what happened
Expected: the newest thing (last week's check-in, or last month's summary) once. Summaries written for past months as a backfill are history, not news.
Happened: each read brings up the next older one: October, September, August... nine presses and nine trips back to Home. Last week's check-in, the only current one, appears only after all of them. There's no "mark all as read". A new user who imports ten months gets this as their second day in the app.

## Suspected files and cause
`apps/insights/checkins.py` `latest_unread()`: any unread monthly summary, whatever its age, goes before the weekly check-in; `apps/insights/summaries.py` leaves backfilled months unread. Reading the latest could mark older ones read, or a backfill could start as read.

## History
- cycle 1: logged
- fixer 6: fixed in 78c8d6e. Only the newest summary and the newest weekly check-in are news; older ones wait on the Insights page.
- cycle 1 retest: after ten were written, only November's summary and then last week's check-in came up; two reads and Needs you is done with them (tester 1, 689c8fc)
