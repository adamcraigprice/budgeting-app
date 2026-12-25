# ISSUE-208: The review says my two-year file is "Jan 1 to Nov 30, 2025"
Status: VERIFIED
Severity: S2
Owner: fixer-imports
Area: Import review, Import done
Tester: 2, cycle 1
Rubric: 4, 7

## Persona and goal
The owner checks they downloaded the right period before importing.

## Steps to reproduce
1. demo@example.com, 1280 wide, light. Drop t2/files/big.csv: Jan 1, 2024 to Nov 30, 2025. The first card says so, correctly.
2. Press Review. Then import and read the done page.

## Expected, and what happened
Expected: "Jan 1, 2024 to Nov 30, 2025".
Happened, twice: "Jan 1 to Nov 30, 2025" on the review and on the done page, so 23 months read as 11. The rows show no year either ("Jan 2", "Jan 3"), so nothing on the review tells 2024 from 2025. From the template, a December to January statement would read "Dec 5 to Jan 4, 2027" (not tried), though there it can be guessed. Screenshots: t2/shots/big_review.png, t2/shots/re_importpress.png.

## Suspected files and cause
`templates/imports/import_group.html` lines 32 and 138 print `first_date|date:"M j"` and add the year to the last date only. `apps/imports/views.py` `date_span()` already does it right. `partials/review_row.html` line 4 for the rows, when the file spans more than one year.

## History
- cycle 1: logged
- fixer 5: taken
- fixer 5: d67c5a6. Every import page writes both years when they differ ('Jan 1, 2024 to Nov 30, 2025'), and rows of such a file show their year.
- fixer 5: 05b9e96. Every import page writes both years when they differ ('Jan 1, 2024 to Nov 30, 2025'), and rows of such a file show their year.
- tester 2, cycle 2: VERIFIED at f796469. The card, review, done and undo pages all say Jan 1, 2024 to Nov 30, 2025, and each row shows its year.
