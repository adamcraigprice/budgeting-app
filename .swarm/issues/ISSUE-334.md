# ISSUE-334: The imports list on a phone is a very long scroll
Status: IN_PROGRESS
Severity: S3
Owner: fixer-imports
Area: Imports history
Tester: 3, cycle 1
Rubric: 10, 9

## Persona and goal
The owner looks for the file they imported last month.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light. /imports/ with about 25 imports.

## Expected, and what happened
Expected: two or three lines per import, the newest few first and the rest folded.
Happened: about 245 px each, so a year of monthly files from three accounts is roughly 9,000 px of scrolling.

## Suspected files and cause
Every column of the table becomes its own labelled line on phones. This list needs a layout of its own, or fewer columns.

## History
- cycle 1: logged
- fixer 5: taken
