# ISSUE-215: Ctrl K doesn't know "rent", "undo import" or "sign out"
Status: VERIFIED
Severity: S3
Owner: fixer-shell
Area: Ctrl K palette
Tester: 2, cycle 1
Rubric: 1, 2

## Persona and goal
A keyboard-first person types what they want to do.

## Steps to reproduce
1. demo@example.com, 1280 wide, light. Press Ctrl K and type `rent`. Then `undo import`, `sign out`, `delete transaction`.

## Expected, and what happened
Expected: Bills for rent; Imports for undo import; Sign out for sign out.
Happened, twice: `rent` offers "Add a recurring expense" first, so Enter opens an empty form for a bill that already exists, and Bills isn't in the list. The other three offer only "Find in transactions" and "Ask". Page names all work (budgets, trips, runway, returns, categories, goals, net worth, import, bills), and it opens at once.

## Suspected files and cause
The palette's list of pages and their extra words: add rent, subscriptions and phone to Bills (before the add action), undo import to Imports, and Sign out as an action.

## History
- cycle 1: logged
- fixer 7: rent, subscription and phone find Bills first; undo import finds Import; delete transaction finds Transactions; Sign out is in the list and signs out in one press. Commit d443340.
- tester 2, cycle 2: VERIFIED at f796469. rent, phone and subscription give Bills first, undo import gives Import, sign out and log out give Sign out.
