# ISSUE-304: Reviewing an import on a phone: one word per line, and very long
Status: READY_FOR_RETEST
Severity: S2
Owner: fixer-imports
Area: Import review
Tester: 3, cycle 1
Rubric: 10, 7, 9

## Persona and goal
The owner imports a card statement from the phone and checks the rows.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light.
1. /imports/new/, choose a CSV with about 40 rows, press Review.
2. Look at "Worth a look".

## Expected, and what happened
Expected: a row reads in two or three lines: merchant and amount, then the category.
Happened: the merchant and its notes get a column 99 px wide, so "(a built-in rule said Dining)" runs down one word per line. Rows are 230 to 410 px tall, and 16 rows make a page about 6,000 px long. Screenshots: t3/shots/j3c-1f.png, m6.png, j3e-1f.png.

## Suspected files and cause
`static/css/app.css`, about 2775-2890: `.ledger .c-pick { width: 4rem }` and `.ledger .c-amount { width: 8.5rem }` are more specific than the phone rule `.ledger td { width: auto }` inside `@media (max-width: 699px)`, so the grid becomes 64 + 99 + 136 px.

## History
- cycle 1: logged
- fixer 5: taken
- fixer 5: 42511b0 and 096c119. The merchant and category columns get the phone's width: 40 rows are 111 to 134 px each, and nothing runs one word per line.
