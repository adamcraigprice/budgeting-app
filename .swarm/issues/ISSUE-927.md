# ISSUE-927: The weekly check-in says all 6 budgets are under when Groceries has nothing left
Status: OPEN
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
