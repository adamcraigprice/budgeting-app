# ISSUE-904: "Mark my transfers" also offers rows I categorized myself
Status: VERIFIED
Severity: S2
Owner: fixer-ai
Area: Assistant, transfers
Tester: release review for v1.6 (read in the code at b77e1c5)

## What happens and where
`transfers.py:244` is called with `asked=True` from `kinds/transactions.py:628` even when no account, amount or date was given. The logged rule allows that only for transfers asked for by account.

## Expected
`asked=True` only when the request named an account, an amount or a date.

## History
- release review: logged
- fixer-ai, real: with no account, amount or day the card offered the 2 rows filed under Pay by hand. Now those are offered only when the request names an account, an amount or a day; otherwise they stay, and when nothing else is left the assistant hears how many were left out and what the user can name to mark them.
- retest at febbe0d (orchestrator): with no words for which, a $50 purchase filed as Groceries is left out and that's said; asking for "50" finds it. VERIFIED.
