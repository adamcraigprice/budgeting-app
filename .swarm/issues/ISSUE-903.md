# ISSUE-903: A category answer cut off for length counts as "no suggestion" for good
Status: VERIFIED
Severity: S2
Owner: fixer-ai
Area: Category suggestions
Tester: release review for v1.6 (read in the code at b77e1c5)

## What happens and where
Truncated JSON raises `InvalidOutput`, which is in `GIVE_UP` (`suggestions.py:125,320`, `gateway.py:689`).

## Expected
A cut-off is told apart from a wrong answer: the rows stay queued and a smaller batch is tried.

## History
- release review: logged
- fixer-ai, real: 6 rows whose answer was cut off were all marked as looked at with nothing suggested. The gateway now tells a cut-off (logged as cut_off) from a wrong answer; nothing is saved from it, the rows stay queued and half as many are asked about, for the rest of the run. Cut off for a single row: that row is given up and the run stops with the reason, so a model that thinks too long can't use up the limit or the queue. Not checked live: Groq may refuse a cut-off JSON answer itself (a 400), which already keeps the rows queued but doesn't shrink the batch.
- retest at febbe0d (orchestrator): read in the code and covered by its tests (a cut-off answer needs a live model to see for real). VERIFIED.
