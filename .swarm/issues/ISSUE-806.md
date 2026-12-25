# ISSUE-806: Wednesday's coffee closes the card for Monday's, which I never confirmed
Status: VERIFIED
Severity: S3
Owner: fixer-small
Area: Assistant, proposals
Tester: the orchestrator, from reading 7eab565 (split off from ISSUE-801)
Rubric: 8, nothing is lost

## Steps to reproduce
In one chat, propose "coffee 5 at Tim Hortons" and don't confirm it. Two days later, in the same chat, propose "coffee 5.50 at Tim Hortons".

## Expected, and what happened
Expected: both wait. Corrections come within minutes; another day's purchase is another purchase.
Happens now: the same place or amount replaces the earlier card whatever the day, so Monday's closes. The new card says so and offers Keep both, but it's easy to miss.

## Suspected files and cause
`proposals.replace_earlier` in `apps/ai/proposals.py` looks at every waiting proposal in the chat. Look only at purchases proposed on the same local day as the new one (`created_at`); the purchase's own date still doesn't count, so "no, it was yesterday" keeps working.

## History
- logged by the orchestrator while reviewing the fix for ISSUE-801
- fixer 7: fixed in 7e5c422. Only purchases proposed on the same local day (`created_at`) are replaced; other kinds, such as a budget, as before. Tested without the browser.
- retest at ff2598a (orchestrator, on a scratch copy): cards from two days ago and today both wait; "no, it was yesterday" replaces only today's; confirming what waits adds exactly two rows. VERIFIED.
