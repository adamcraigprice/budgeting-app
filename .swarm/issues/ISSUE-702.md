# ISSUE-702: Changing the same row's category twice by keyboard loses my place on the page
Status: OPEN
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
