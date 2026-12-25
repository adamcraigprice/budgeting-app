# ISSUE-204: The one-off total is $7,341.93 on one page and $7,314.01 on four others
Status: VERIFIED
Severity: S2
Owner: fixer-money
Area: One-off spending, Trips, Home, Trends, Runway, Scenarios
Tester: 2, cycle 1
Rubric: 4

## Persona and goal
The owner reads "leaving out $7,314.01 of one-off spending" on Home and presses through to see what that is.

## Steps to reproduce
1. demo@example.com after a reset, 1280 wide, light.
2. Home, Trends, Runway and Scenarios: "Leaving out $7,314.01 of one-off spending (New York reading week trip, 2 large purchases)". Press "See one-offs".
3. One-off spending: the total is 7,341.93 CAD, with the trip at 105.53 CAD (13 expenses). Trips says $105.53 too.

## Expected, and what happened
Expected: the page that explains the number adds up to the number.
Happened: $27.92 apart. That is Lazeez Shawarma on Oct 18, during the trip. The One-off and Trips pages leave it out; the forecasts count it as everyday spending, so the trip still lifts them a little. Screenshot: t2/shots/re_oneoffs.png.

## Suspected files and cause
`apps/transactions/oneoffs.py` `_recurring_keys(user, rows)` looks for regular charges only among the rows of the span it was given. In a Sep to Nov window three Lazeez visits happen to look like a regular bill, and bills are never one-off; over 12 months they don't. Checked in the shell: `OneOffs.for_user()` gives 7,314.01 with 'lazeez shawarma' among the recurring keys for Sep 1 to Nov 30, and 7,341.93 without it for Sep 1 to Dec 24 and for the year. Whether a merchant is a bill should come from one fixed window, whatever span is asked for.

## History
- cycle 1: logged
- fixer 6: fixed in d2345da. Every page says $7,341.93: whether a merchant is a bill is worked out from its charges up to today, whatever the span.
- tester 2, cycle 2: VERIFIED at f796469. Home, Trends, Runway (3, 6 and 12 months), Scenarios and One-off spending all say $7,341.93; the trip is $105.53 (13 expenses) on both its pages.
