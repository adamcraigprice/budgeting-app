# ISSUE-203: Bills sometimes says my last rent was $1,250.00 on Aug 1, when it was $780.00 on Dec 1
Status: VERIFIED
Severity: S1
Owner: fixer-money
Area: Plan, Bills (Last charge)
Tester: 2, cycle 1
Rubric: 4

## Persona and goal
The owner checks that this month's rent went through.

## Steps to reproduce
1. demo@example.com, 1280 wide, light, /planning/recurring/, "Other recurring expenses", the Rent row.
2. Restart the server and look again, a few times. (Which answer you get is fixed when the server process starts.)
3. Or, without restarts: run `recurring.audit(user, date(2026, 12, 24))` in the shell with PYTHONHASHSEED=1, then 2.

## Expected, and what happened
Expected: "$780.00 monthly, last charge 1 Dec 2026, $780.00", always.
Happened: some server starts show "1 Aug 2026, $1,250.00" (seen on three page loads across two starts), others "1 Dec 2026, $780.00". In the shell: seeds 1, 3, 4, 5 and 6 give Aug 1 and $1,250.00, seed 2 gives Dec 1 and $780.00. In production it would change from one request to the next, since each Vercel instance is its own process. The wrong answer also feeds whatever compares the last charge with the planned amount. Screenshot: t2/shots/dk_planning_recurring_.png.

## Suspected files and cause
`apps/planning/recurring.py` `audit()`: `key = next((k for k in keys if groups.get(k)), None)`. `keys` is a Python set of two strings, "northdale student rentals" (the bill's merchant) and "rent" (its label, which is also the name of an older $1,250.00 rent from the summer), and a set's order changes with each process. Try the merchant's key first, or take the charges of both keys and use the newest.

## History
- cycle 1: logged
- fixer 6: fixed in 989b422. The merchant's charges come first, in a fixed order; the label's only when the merchant has none.
- tester 2, cycle 2: VERIFIED at f796469. Four server starts and three hash seeds: Rent is always $780.00, Dec 1, 2026.
