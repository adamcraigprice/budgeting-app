# ISSUE-805: A download made in the evening is named with tomorrow's date
Status: OPEN
Severity: S3
Owner: fixer-cards
Area: Your data
Tester: 4, retest
Rubric: 11

## Persona and goal
The owner downloads their data on Dec 24 at 10:30 p.m.

## Steps to reproduce
Settings, Your data, Download my data, any time after 7 p.m. in Toronto (8 p.m. in summer).

## Expected, and what happened
Expected: budget-export-2026-12-24.zip.
Happened: budget-export-2026-12-25.zip.

## Suspected files and cause
`apps/users/export.py` line 254 takes the UTC date: `(now or timezone.now()).date()`. Use `timezone.localdate()`.

## History
- retest of cycle 1: logged at a273b3f, found with fake model answers
