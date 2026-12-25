# ISSUE-333: "orthdale Student Rentals" in Top merchants
Status: VERIFIED
Severity: S3
Owner: fixer-phone
Area: Trends, Top merchants chart
Tester: 3, cycle 1
Rubric: 10, 11

## Persona and goal
The owner reads where the money went.

## Steps to reproduce
demo@example.com, 360 x 740, light. /trends/, Top merchants.

## Expected, and what happened
Expected: the whole name, or one shortened at the end with "...".
Happened: the first letter of "Northdale Student Rentals" is cut off at the left edge.

## Suspected files and cause
The chart's label axis is narrower than the longest name; shorten long labels in `static/js/charts.js`.

## History
- cycle 1: logged
- 2026-12-25 fixer-phone: a name takes at most 40% of the chart's width and is shortened at its end (7514cb4), in Top merchants and Month over month; pressing the bar shows the whole name. Viewed at 360, 390, 1280.

## Retest notes
- tester 3, retest on 09f0f74: 360 px: 'Northdale Student...' with its first letter. t3/shots/rvm.png.
