# ISSUE-707: Runway blames credit cards when it's the chequing account that is overdrawn
Status: VERIFIED
Severity: S3
Owner: fixer-last
Area: Runway
Tester: 3, on ff2598a, 390 x 844
Rubric: copy is true and says what to do next

## Steps to reproduce
A user whose only account is a chequing account at -$50.00, with a few months of spending. Open Plan, Runway. The same happens with a card that has been overpaid.

## Expected, and what happened
Expected: a reason that fits, such as "Your accounts add up to less than nothing, so there's nothing to run down."
Happened: "Your credit card balances are more than your cash, so there's nothing to run down.", for someone with no card at all, or with a card that adds $20.00.

## Suspected files and cause
`templates/planning/runway.html` line 57: the note shows whenever `out.start <= 0`, whatever the reason.

## History
- fixer-last: cards are named only when they are more than the cash; an overdrawn account, with or without a card, reads "Your cash accounts add up to less than nothing, so there's nothing to run down."; exactly zero reads "You have no cash left over, so ..." (3e9484b)
- retest: logged (found while on 704)
- retest at 3e9484b (orchestrator): an overdrawn chequing account reads "Your cash accounts add up to less than nothing". VERIFIED.
