# ISSUE-805: A download made in the evening is named with tomorrow's date
Status: VERIFIED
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
- tester 4, second retest at 0ea0023 with fake answers, no live AI: at 03:5x UTC on Dec 25 (Dec 24 in Toronto) the download is budget-export-2026-12-24.zip and the README's Exported line has the local time. The names of an import and of an account deletion were not tried.
- fixer-cards: retest of cycle 1: the file name, the README's Exported line and the names of an import and an account deletion use local time (0ea0023). Times inside the CSVs stay UTC, as the README says
- retest of cycle 1: logged at a273b3f, found with fake model answers
