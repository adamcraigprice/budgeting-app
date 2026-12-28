# ISSUE-927: The weekly check-in says all 6 budgets are under when Groceries has nothing left
Status: VERIFIED
Severity: S3
Owner: fixer-ai
Area: Weekly check-in
Tester: orchestrator, live check on Dec 28 (5619914)

## Steps
1. As the demo user on Dec 28, 2026, write the check-in for Dec 21 to 27 (`checkins.generate`).

## Expected, and what happened
Groceries is $55.00 a week and began that week $117.15 overspent, so its budget was $0.00 and nothing was spent. Home says "Groceries is $80.16 over" on the same day.
Happened: "All 6 budgets are under", then "since every budget held so comfortably". The plain version, without AI, says "6 on track, 0 over".

## Suspected cause
`checkins._budgets` counts every row that isn't `over` as `under`, and a row with nothing left because of an earlier overspend is one of those.

## Done when
Such a budget is in neither count. Both the AI's numbers and the plain text say it had nothing left after what was overspent before. A budget that was simply spent to the cent keeps today's wording.

## History
- live check: logged
- fixer-ai, fixed: a budget an earlier overspend left nothing for, with nothing spent since, is in neither count. The AI gets under 5, over 0, nothing_left 1, and on the row "had nothing left after $117.15 overspent before", with a rule in both prompts never to say every budget held. The plain check-in says "Budgets: 5 on track, 0 over. Groceries had nothing left after $117.15 overspent before."; the monthly summary counts it out of "Budgets kept" and lists it under What to watch (only a monthly budget can be in that state there). Spent to the cent stays on track, also when an overspend had made the budget smaller. Home and the check-in's table were read, not changed: they show $0.00 left with the overspend beside it. Check-ins already written keep their text. To try live: write the check-in for Dec 21 to 27 again as the demo user.
- live retest at 829a77a, Dec 28, GLM-5.4 (orchestrator): the same check-in now says "The Groceries weekly budget had nothing left after $117.15 overspent before", counts 5 on track, and no longer says every budget held. VERIFIED.
