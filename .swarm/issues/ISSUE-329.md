# ISSUE-329: The last row of the spending calendar has its bottom cut off
Status: OPEN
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
