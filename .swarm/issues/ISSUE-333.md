# ISSUE-333: "orthdale Student Rentals" in Top merchants
Status: OPEN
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
