# ISSUE-104: "What you pick is remembered for that merchant", but the same shop two rows down stays uncategorized
Status: VERIFIED
Severity: S2
Area: Import review
Tester: 1, cycle 1
Rubric: 1, 7, 13

## Persona and goal
Sam reviews a card statement and gives Lazeez Shawarma a category once.

## Steps to reproduce
1. Drop `t1/samples/cibc-visa-2026-12.csv` as a user with no earlier rules, open the review. "Worth a look" lists Lazeez Shawarma twice (Dec 7 and Dec 23).
2. Pick Dining for the first one. The second stays "Uncategorized".
3. Import.

## Expected, and what happened
Expected: the second row follows (on the page, or at least when importing), as the line at the top promises.
Happened: the Dec 23 row is saved uncategorized, the recap says "2 transactions still need a category", and Home lists it as Uncategorized. The person has to answer the same question twice in one sitting. With a real month (ten visits to one place) that is ten times. Screenshots: t1/shots/j2-review-picked.png, t1/shots/j2-home2.png.

## Suspected files and cause
The rule taught by the pick is only used for later files. `static/js/imports.js` `importReview` could copy a pick to untouched rows of the same merchant; `apps/imports/services.py` (confirm) could apply the new rules to the review's own untouched rows.

## History
- cycle 1: logged
- fixer 5: 8aceb59. Picking a category fills in the merchant's other untouched rows (all files, folded groups too) and says 'Also on 1 other row from this merchant'. Changing one of those on its own makes it an exception. Matched transfers and e-transfers don't follow (a bare e-transfer's merchant doesn't say who it was to).
- cycle 1 retest: a pick goes on the merchant's other rows in every file, a row set by hand stays when the first pick is corrected, and it's saved that way (tester 1, 689c8fc)
