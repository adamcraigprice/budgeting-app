# ISSUE-324: The Plaid guide slides sideways on a small phone
Status: VERIFIED
Severity: S3
Owner: fixer-phone
Area: /plaid/guide/
Tester: 3, cycle 1
Rubric: 10

## Persona and goal
A friend sets up Plaid on a small phone.

## Steps to reproduce
demo@example.com, 360 x 740, light. Open /plaid/guide/.

## Expected, and what happened
Expected: no sideways scroll. Every other page passes at 360.
Happened: the page is 366 px wide, because `https://copiamoney.vercel.app` in code style doesn't wrap.

## Suspected files and cause
`code` has no `overflow-wrap: anywhere` in `static/css/app.css`.

## History
- cycle 1: logged
- 2026-12-25 fixer-phone: already fixed by 9b6557e (long text wraps on every page); /plaid/guide/ has no sideways scroll at 360.

## Retest notes
- tester 3, retest on 09f0f74: /plaid/guide/ is 360 px wide at 360.
