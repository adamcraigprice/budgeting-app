# ISSUE-207: Importing or undoing two years of transactions takes about 20 seconds, and the buttons don't react
Status: VERIFIED
Severity: S2
Owner: fixer-imports
Area: Import (Import, Undo)
Tester: 2, cycle 1
Rubric: 9, 7

## Persona and goal
Someone's first evening with the app: they drop in a two-year card export.

## Steps to reproduce
1. demo@example.com, 1280 wide, light. Drop t2/files/big.csv (2,000 rows, Jan 2024 to Nov 2025), CIBC Student Visa, Review, Import.
2. On the done page press Undo, then "Undo import".

## Expected, and what happened
Expected: a few seconds, or a line such as "Importing 2,000 transactions...", and a button that shows it was pressed.
Happened:
- Review: 7.7 s, with "Adding to the review..." (good), then a 4.8 MB page with 69,000 elements.
- Import: 17 to 20 s. Undo: 12 to 18 s. On undo the page looks exactly the same half a second after the press, with a live button (t2/shots/u3_press.png). I didn't manage to photograph the moment after Import; its form has no busy text either.
- Measured without the browser: 26,000 to 29,800 queries to import, 28,000 to undo, about 13 to 15 per row. SQLite answers those in no time here. On a real database over a network, at an assumed 1 ms each, that is half a minute more, and at 10 ms it passes Vercel's 300 s limit. Not tested on Postgres.
The result is right: undo brings back all 427 rows' totals exactly.

## Suspected files and cause
`apps/imports/services.py` `confirm_group()` / `confirm_batch()` and the undo save and audit rows one at a time. Bulk inserts for transactions and their audit events, and one lookup for rules, would cut nearly all of it. The busy text exists for uploads only (`static/js/imports.js`); ISSUE-302's shared busy button would cover both presses.

## History
- cycle 1: logged
- fixer 5: taken
- fixer 5: 97d8f84. big.csv (2,000 rows): import 30,685 queries -> 526 (12.0 s -> 1.2 s in the service, about 4 s in the browser), undo 27,456 -> 58 (10.5 s -> 0.5 s). Compared before and after on the demo user with 40 rows unticked and categories picked: the same 1,960 transactions, 50 rules, and 2,012 and 1,961 audit events with the same contents; undo exact. The queries no longer grow with the rows, only with the merchants re-taught and transfers linked. Both buttons show the busy state from ISSUE-302. Brokerage activity undo is bulk too. Not tried on Postgres. Not changed: the review page of 2,000 rows is still about 5 MB.
- tester 2, cycle 2: VERIFIED at f796469. In the browser: review 5.5 s, import of 2,000 rows 2.8 s, undo 1.3 s, and both buttons show a spinner as soon as they're pressed. The database is back to the same totals after the undo.
