# ISSUE-929: A refund makes a used-up budget count as on track again
Status: VERIFIED
Severity: S3
Owner: fixer-ai
Area: Weekly check-ins, monthly summaries
Tester: release review for v1.6.1 (docs/issues.md, ISSUE-21)

## Steps
1. A $55.00 weekly budget that carries over, $117.15 overspent before this week, and a $5.00 refund this week.
2. Write the week's check-in.

## Expected, and what happened
Expected: "0 on track, 0 over. Shopping had nothing left after $117.15 overspent before.", as without the refund.
Happened: "Budgets: 1 on track, 0 over."

## Suspected cause
`BudgetRow.used_up_before` (`apps/budgets/summary.py`) looks for spending of exactly zero; a net refund is below zero. `apps/budgets/rollover.py` says a net refund counts as $0 spent.

## Done when
A net refund counts as nothing spent here too, in the check-in, the AI's numbers and the monthly summary, with a refund case in each one's tests.

## History
- release review: logged
- fixer-ai, fixed in 92e7503: `used_up_before` counts a net refund as nothing spent, unless it's more than what the overspend still takes, and such a budget's "left" is $0.00. Refund cases ($5.00, exactly what's missing, more than what's missing) for the check-in, the AI's numbers and the monthly summary. 454 tests over apps/insights and apps/budgets pass.
- retest at 1777fcf, Dec 28 (orchestrator): read in the code; its refund tests pass in the full suite. VERIFIED.
