# ISSUE-701: Pressing the lower right of a transaction does nothing
Status: VERIFIED
Severity: S3
Owner: fixer-small
Area: Transactions list on a phone
Tester: 3, retest of 322 (09f0f74)
Rubric: 10, 11

## Persona and goal
The owner opens a transaction with their right thumb.

## Steps to reproduce
demo@example.com, 390 x 844, touch, light.
1. /transactions/. Press a row on the same height as its category picker, but to the right of it, under the amount.
2. Press the same row on its name, or on the amount.

## Expected, and what happened
Expected: the row opens from anywhere that isn't the picker (322).
Happened: step 1 does nothing, on every row I tried (4 spots, 2 rows). Step 2 opens it. The strip is about 145 x 44 px, close to a fifth of the row, and nearest to a right thumb.

## Suspected files and cause
`static/js/layout.js`, the last block: presses inside `form` are skipped, and the picker's form fills the row's width. The `select` is in that list already, so `form` can go, or the form can be as wide as its picker.

## History
- retest: logged
- fixer 7: fixed in 1458c77. The picker itself still only opens the picker.

## Retest notes
- tester 3, retest on 7e5c422: The strip right of the picker opens the row from 14 px out (14, 20, 40, 90 px) and so does the amount. At 4 and 8 px the tap goes to the picker, so nothing is dead. The picker never opens the row.
