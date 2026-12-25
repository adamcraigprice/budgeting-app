# ISSUE-702: Changing the same row's category twice by keyboard loses my place on the page
Status: VERIFIED
Severity: S3
Owner: fixer-small
Area: Transactions, keyboard
Tester: 3, split off from ISSUE-303 by the orchestrator
Rubric: keyboard use

## Steps to reproduce
demo@example.com, 1280 wide. In the transactions list, with the keyboard only, change a row's category, then change the same row again and leave with Tab.

## Expected, and what happened
Expected: the focus moves on to the next control. Happened: the focus is lost, so the next Tab starts from the top of the page. See the note in ISSUE-303.

## History
- logged from tester 3's retest report
- fixer 7: fixed in f8fb35a. "Also move N others" keeps the focus when its row is swapped, and Tab goes on to the next row. Left as is: if the second change leaves no others to move, the button is gone and the focus with it.

## Retest notes
- tester 3, retest on 7e5c422: Second change in the same row, then Tab: focus stays where Tab put it after the save (2 rows), and the next Tab moves on. Known and not tried here: focus can be lost if 'Also move' disappears.
