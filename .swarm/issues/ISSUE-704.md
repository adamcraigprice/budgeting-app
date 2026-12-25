# ISSUE-704: When my accounts add up to less than nothing, Net worth shows "$-50.00"
Status: READY_FOR_RETEST
Severity: S3
Owner: fixer-last
Area: Net worth
Tester: fixer-small noticed it while on ISSUE-214; logged by the orchestrator
Rubric: 4, amounts formatted like $1,234.56

## Steps to reproduce
A user whose only account that counts as an asset is an overdrawn chequing account (-$50.00). Open Net worth.

## Expected, and what happened
Expected: "−$50.00", as everywhere else. Happened: "$-50.00" under Assets.

## Suspected files and cause
Templates that write a dollar sign before the `money` filter where the figure can be negative; `signed_money` puts the minus first. Check every such total, not only this one.

## History
- fixer-last: 704 and 602 fixed together: every figure that can fall below zero is signed (Net worth, Home, Budgets, safe to spend, Trends, Runway, check-ins, summaries); an overpaid card adds in "By type" and Runway; the minus stays on the amount's line in the tiles (90a49a1)
- logged by the orchestrator from fixer-small's report
