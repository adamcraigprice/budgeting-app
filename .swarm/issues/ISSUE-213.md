# ISSUE-213: A file dropped into the wrong account says its rows start unticked, but all 30 are ticked
Status: VERIFIED
Severity: S3
Owner: fixer-imports
Area: Import review
Tester: 2, cycle 1
Rubric: 7, 3

## Persona and goal
The owner picks chequing by mistake for a Visa file that is already in the app.

## Steps to reproduce
1. demo@example.com after a reset, 1280 wide, light. Drop t2/samples/cibc-visa-2026-12.csv (already imported into CIBC Student Visa).
2. Change "Goes into" to BMO Student Chequing. Press Review.

## Expected, and what happened
Expected: the copy matches the ticks. Since the same file is already in another account, starting unticked would be the safer choice.
Happened, twice: the review warns well ("This looks like a CIBC file, but BMO Student Chequing is at BMO", "You've uploaded this exact file before"), then says "Rows that are already there start unticked." All 30 are ticked, because they aren't in *this* account, and the button offers to import them. Someone who trusts the sentence counts December's card spending twice. Screenshot: t2/shots/wrong_rev.png.

## Suspected files and cause
`templates/imports/import_group.html` prints the sentence whenever the file was seen before, without checking that the earlier import went into the same account.

## History
- cycle 1: logged
- fixer 5: taken
- fixer 5: d67c5a6. A file already imported into another account starts unticked, and the review says why and links to undo that import (after which the rows start ticked). If the other upload is only waiting, it says the rows start ticked and to import into one account only.
- fixer 5: 3ea8676. A file already imported into another account starts unticked, and the review says why and links to undo that import (after which the rows start ticked). If the other upload is only waiting, it says the rows start ticked and to import into one account only.
- tester 2, cycle 2: VERIFIED at f796469. The Visa file into chequing: all 30 rows start unticked, the review says it's already in CIBC Student Visa and why, links to undo that import, and the button reads Finish without importing.
