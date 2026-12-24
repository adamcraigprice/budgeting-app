# ISSUE-331: A double tap on Confirm adds a red "Nothing in this bundle is waiting for you"
Status: OPEN
Severity: S3
Owner: fixer-ai
Area: AI proposals
Tester: 3, cycle 1
Rubric: 3, 9

## Persona and goal
The owner taps Confirm twice on a slow connection.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light, answers delayed by 3 s. Ask for a purchase to be added, then press Confirm twice, 0.9 s apart.

## Expected, and what happened
Expected: only "Done: Add Bao Corner...".
Happened: it's added once, as it should be, but the green message is followed by a red one that reads as a failure and uses the word "bundle". Screenshot: t3/shots/m27.png.

## Suspected files and cause
`apps/ai/proposals.py` line 395. ISSUE-302's submit handler would prevent most of it. When everything was already confirmed, say "You've already confirmed this" without the red.

## History
- cycle 1: logged
