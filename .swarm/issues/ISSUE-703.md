# ISSUE-703: With very large text, the assistant's count covers part of the Spending icon
Status: VERIFIED
Severity: S3
Owner: fixer-small
Area: Phone tab bar
Tester: 3, split off from ISSUE-306 by the orchestrator
Rubric: large text

## Steps to reproduce
390 wide, text at 200%, with a two-digit count on Assistant in the bottom bar.

## Expected, and what happened
Expected: the count sits on its own icon. Happened: it covers part of the Spending icon beside it. See the note in ISSUE-306.

## History
- logged from tester 3's retest report
- fixer 7: fixed in ce36235. At 390 px and 200%: count 128-156, Spending icon from 173.

## Retest notes
- tester 3, retest on 7e5c422: 390 at 200% text with 24 waiting: the count spans 128 to 159, the Spending icon starts at 173.
