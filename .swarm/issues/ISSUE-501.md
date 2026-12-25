# ISSUE-501: How long sign-up takes tells you whether an email already has an account
Status: VERIFIED
Severity: S2
Area: Sign-up
Tester: 1, cycle 1
Owner: fixer-small
Rubric: privacy (nothing may reveal whether an email has an account)

## Persona and goal
Someone who wants to know if a friend uses this budgeting app types the friend's email on the sign-up page.

## Steps to reproduce
1. Signed out, send the sign-up form for a new address, then for demo@example.com, five times each, and time the answers (script: t1/timing.py).

## Expected, and what happened
Expected: the same page after about the same time. The pages are the same, word for word (ISSUE-110).
Happened, on this machine, POST /accounts/signup/ until the redirect:
- new address: 312 to 410 ms, median 374
- demo@example.com: 10 to 19 ms; empty@example.com: 12 to 21 ms, median 13
The ranges never overlap, so one try is enough. An earlier run on bf2a00c gave 512 to 788 ms against 13 to 41. Not measured on Vercel, where the network adds noise.

## Suspected files and cause
Not caused by the ISSUE-110 fix. allauth's `BaseSignupForm.try_save` hashes the password and saves only when the address is new; for an existing one it just sends the "account already exists" email. Hashing the typed password in that case too (as Django's sign-in does for an unknown user), in the sign-up form or `apps/users/adapters.py`, would close most of the gap.

## History
- cycle 1 retest: logged
- fixed in ef7cd4d: a taken address gets the same password hashing, and a new account's 22 default categories are saved together (170 queries down to a few). About 10 ms is left. Medians on this machine: new 212 ms, taken 201 to 202; password reset 5 to 6 ms either way
- cycle 1 retest 2: median 215 ms for a new address, 202 and 203 for taken ones, ranges overlapping (5 tries each, this machine). Same page, redirect and cookies word for word; each address gets one email, which only its owner sees (tester 1, 9528242)
