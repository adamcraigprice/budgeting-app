# ISSUE-922: Two identical forms sent at the same moment are both saved
Status: VERIFIED
Severity: S2
Owner: fixer-last
Area: Every form
Tester: release review for v1.6 (at b77e1c5)

## What happens and where
`apps/core/middleware.py:100-107`: `SentTwiceMiddleware` stores the hash only when the first answer is finished, and a slower request that saves the whole session can erase it. Simulated: two identical POSTs 0.1 s apart both ran.

## Expected
The form is claimed before the view runs, outside the session, and let go when it's refused or fails.

## History
- fixer-last: a form is claimed in the cache (`cache.add`, a keyed hash of session and form) before its view runs, and let go when the view raises, errors or refuses. A copy arriving meanwhile waits 1 s, then goes where the first went, runs itself if the first was let go, or gets "Your first press is still being saved. Check whether it is there before you send it again." A claim left by a request killed half-way ends after 60 s, and a fresh page can send at once. Where it went stays in the cache 5 minutes, so a slower request saving the session cannot erase it. On my server with the database cache and a 0.5 s save, twins 0.1 and 0.3 s apart saved 2 before and 1 now; with a 3 s save, 1 and the honest message. Two forms from two pages still save twice. Cost: two cache calls per form (6 small queries when done, 4 when refused, as Django counts and looks before writing) (c8218e3)
- release review: logged
- retest at febbe0d (orchestrator), on Postgres with the database cache: three identical forms at once save one row, two separate forms at once save two, three runs, no errors. VERIFIED.
