# ISSUE-118: The same amounts and dates are written four different ways
Status: IN_PROGRESS
Severity: S3
Owner: fixer-money
Area: Accounts, Imports, Transfers, Budgets, Net worth
Tester: 1, cycle 1
Rubric: 4, 3, 11

## Persona and goal
Anyone going from Home to Accounts or Import.

## Steps to reproduce
demo@example.com or sam.shop@example.com, 1280 wide, light. Compare Home with:
1. /banking/accounts/ and an account's page: "2,449.36 CAD", "412.35 CAD owed", "24 Dec 2026" (Home and Net worth: "$2,449.36", "Dec 24").
2. /imports/: the link to each import is "2026-12-24 12:05", its dates "1 Dec 2026 to 22 Dec 2026" (the review of the same import: "Dec 1 to Dec 22, 2026"). Column "Layout" is jargon.
3. An import's own page: "-560.64 CAD" with a hyphen, "imported 2026-12-24 12:06", "Undone 2026-12-24 12:06".
4. /transactions/transfers/: "250.00 CAD".
5. /budgets/: "55.00 weekly", "2.50 daily", "400.00 monthly" with no $, under rows that say "$323.73 of ≈$243.57".

## Expected, and what happened
Expected: $1,234.56 for Canadian dollars everywhere (a currency code only for USD), one date style, no ISO dates.
Happened: as above. The ISO timestamp is the only way to open an import, so it is also the name people have to pick by. Screenshots: t1/shots/j2-imports-list.png, j2-detail-imported.png, j2-accounts2.png, j5-budgets.png, j5-transfers2.png.

## Suspected files and cause
Older templates that print `amount|currency` and `date|date:"j M Y"` or `"Y-m-d H:i"` directly instead of the `money`/`signed_money` filters: `templates/banking/`, `templates/imports/`, `templates/transactions/` (transfers), `templates/budgets/`.

## History
- cycle 1: logged
- fixer 6: taking the budgets, transfers and plan pages; checking what's left of accounts and imports

## Also seen
- tester 3, cycle 1 (390 x 844): a transaction's own page and its Change category page write "-5.39 CAD (money out)" with a hyphen; One-off spending writes "7,341.93 CAD", "-14.08 USD" and the date "2026-10-19"; AI suggestions write "-12.00 CAD". The transaction page is one tap from a list that says "−$5.39".
