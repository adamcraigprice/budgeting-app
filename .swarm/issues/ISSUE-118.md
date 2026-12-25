# ISSUE-118: The same amounts and dates are written four different ways
Status: VERIFIED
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
- cycle 1 retest: 20 pages read for ISO dates, 'CAD' after amounts, '24 Dec 2026' and hyphen minuses: none left (demo). One percentage on Trends still has a hyphen: ISSUE-503 (tester 1, 689c8fc)

## Also seen
- tester 3, cycle 1 (390 x 844): a transaction's own page and its Change category page write "-5.39 CAD (money out)" with a hyphen; One-off spending writes "7,341.93 CAD", "-14.08 USD" and the date "2026-10-19"; AI suggestions write "-12.00 CAD". The transaction page is one tap from a list that says "−$5.39".
- tester 4, cycle 1 (1280, light): the AI suggestions list writes "312.50 CAD", "-84.75 CAD" and "15 Dec 2026" (t4/shots/sugg-list.png). Answers in the chat are ISSUE-409.
- fixer 6: fixed in 0800743 for accounts, net worth, transactions, transfers, budgets, plan and insights ("Dec 24, 2026", "$1,234.56", a code only for USD). templates/imports/ is done apart by fixer 5 (ISSUE-334).
- fixer 5: 09d8aaa. templates/imports/ done: dates as 'Dec 24, 2026', amounts as '−$12.00 USD' or '$1,234.56', the 'Layout' column is gone.
- tester 3, retest on a273b3f: the import pages (upload card, review, done, undo, list, one import) read 'Dec 1 to Dec 20, 2026' and '−$17.13' at 360 and 390 px; no ISO dates, no 'CAD' after amounts. Status left as it was.
