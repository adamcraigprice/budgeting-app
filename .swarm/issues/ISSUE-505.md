# ISSUE-505: After a partial statement, Home says the bank stopped on Dec 3 and every other page says Nov 30
Status: VERIFIED
Severity: S3
Area: Bank connections banner
Tester: 1, cycle 1
Owner: fixer-small
Rubric: 4

## Persona and goal
The owner's BMO link is stuck. They import a statement that ends before today and check what's still missing.

## Steps to reproduce
1. demo@example.com with BMO Student Chequing on a Plaid link that stopped on Nov 30 (setup: t1/a12.js, then t1/plaid.sh). 1280 wide, light.
2. Import `t1/mine/bmo-part.csv` (through Dec 3). Open Home, Import, then any other page.

## Expected, and what happened
Expected: one date, Dec 3, so the person knows where the next download starts.
Happened (2 of 2, on 42511b0 and 689c8fc): Home "BMO hasn't updated since Dec 3", Import "updated through Dec 3", and the banner on Transactions, Budgets, Plan, Accounts, Insights, Net worth and Settings "BMO hasn't updated since Nov 30. Import a statement to catch up", as if the import hadn't counted.

## Suspected files and cause
The banner in `templates/base.html` prints the Plaid item's own last update; Home takes the date from `apps/imports/coverage.py`.

## History
- cycle 1 retest: logged
- fixed in 1705d6a: the banner takes its day from imports/coverage.py, as Home and Import do
- cycle 1 retest 2: with a statement through Dec 3, Home, Import and the banner on seven other pages all say Dec 3; through Dec 22 it's gone (tester 1, 9528242)
