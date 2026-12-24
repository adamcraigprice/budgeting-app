# ISSUE-330: Importing while the AI is still suggesting categories causes a server error
Status: IN_PROGRESS
Severity: S2
Owner: fixer-ai
Area: Import review, suggestions
Tester: 3, cycle 1
Rubric: 9, 5

## Persona and goal
The owner opens a review and presses Import right away.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light, AI on.
1. Upload a CSV with merchants the app doesn't know. Press Review.
2. Press Import within a couple of seconds, while the AI is still working.

## Expected, and what happened
Expected: the late answer is used for the imported transactions, or dropped quietly.
Happened, twice: POST /ai/suggestions/run/ answers 500 with `ImportRow.NotUpdated: Save with update_fields did not affect any rows`. The import is right and the person sees nothing, but the AI's answer is thrown away, asked and counted a second time on the next page, and the error goes to the log.

## Suspected files and cause
`apps/ai/suggestions.py` `_save()`, about line 474: `row.save(update_fields=...)` on a row the import has removed. Use a filtered `.update()` and skip rows that are gone, or carry the answer over to the transaction.

## History
- triage: raised to S2, an answer the person paid for is thrown away and a 500 is logged
- cycle 1: logged
- fixer 5: taken
