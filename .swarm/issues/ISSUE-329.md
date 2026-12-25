# ISSUE-329: The last row of the spending calendar has its bottom cut off
Status: VERIFIED
Severity: S3
Owner: fixer-phone
Area: Trends, spending calendar
Tester: 3, cycle 1
Rubric: 11, 4

## Persona and goal
The owner looks at the last days of the month.

## Steps to reproduce
demo@example.com, 390 x 844, both themes. /trends/, the calendar, row 28 to 31.

## Expected, and what happened
Expected: whole squares.
Happened: the last row's squares lose their lower edge and corners. Screenshot: t3/shots/c390d-trends.png.

## Suspected files and cause
Probably the scroll box around `.heatmap` in `static/css/app.css` (line 1658) clipping the table; I didn't confirm the rule.

## History
- cycle 1: logged
- 2026-12-25 fixer-phone: the cause was the rule that takes the line off a table's last row, not the scroll box; the calendar is left out of it now (58bef7c). Viewed at 360 light, 390 dark, 1280.

## Retest notes
- tester 3, retest on 09f0f74: 28 to 31 are whole squares, dark at 390. t3/shots/rvm.png.
