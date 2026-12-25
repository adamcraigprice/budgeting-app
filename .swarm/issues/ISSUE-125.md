# ISSUE-125: The floating Import button covers the headings of the review
Status: VERIFIED
Severity: S3
Owner: fixer-imports
Area: Import review
Tester: 1, cycle 1
Rubric: 11, 10

## Persona and goal
Sam reviews a statement before importing it.

## Steps to reproduce
1. Drop `t1/samples/cibc-visa-2026-12.csv` and `wealthsimple-cash-2026-12.pdf`, press Review. 1280 x 900, light, no scrolling.
2. The same at 390 x 844.

## Expected, and what happened
Expected: a bar with its own background across the bottom, so nothing shows through or hides under it.
Happened: the button floats in a small box over the left edge of the list. On a laptop it hides "Ready 27", the heading that says 27 rows are folded and opens them; what's left reads "...ing 14, Groceries 7". On a phone it hides "Worth a look 3" (only "No category yet, or one" shows beside it). Both on the first screen, before any scrolling. Screenshots: t1/shots/j2-review2-fold.png, t1/shots/ph-review.png.

## Suspected files and cause
The sticky submit box of `templates/imports/` review page in `static/css/app.css`: as wide as its button, not the row.

## History
- cycle 1: logged
- fixer 5: taken
- fixer 5: 42511b0. The button sits in a full-width bar at the bottom (on the tab bar on a phone). Also: phone rows no longer squeeze names and 'Built-in match' into a thin column, on the review and on Transactions.
- cycle 1 retest: a full-width bar with its own background; headings and rows readable above it at 1280 x 900 and 390 x 844, before and after scrolling (tester 1, 689c8fc)

## Also seen
- tester 3, cycle 1 (390 x 844): while scrolling the review, the button also covers merchant names and notes on the rows, not only the headings. Screenshots: t3/shots/j3c-1f.png, j3e-1f.png.
