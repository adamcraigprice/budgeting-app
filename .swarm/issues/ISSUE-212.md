# ISSUE-212: "What if I cancel Rent" says it saves $0.00, and doesn't say why
Status: VERIFIED
Severity: S2
Owner: fixer-money
Area: Plan, Scenarios
Tester: 2, cycle 1
Rubric: 4, 2

## Persona and goal
The owner wonders how far the savings would go without rent.

## Steps to reproduce
1. demo@example.com after a reset, 1280 wide, light, /planning/scenarios/.
2. "Cancel a recurring expense", Rent ($780.00 monthly), from Jan 1, 2027. Press "See the scenario".
3. Start again and press "See the scenario" with "No change" left as it is.

## Expected, and what happened
Expected: step 2 explains itself ("Rent already ends on Dec 31, 2026, so cancelling it changes nothing in your plan"). Step 3 says "Pick a change first".
Happened, twice: step 2 fills the page with $0.00 and six months of identical rows. The left side is also wrong in its own terms: recent spending is "$1,594.54 a month", which includes the $780.00 rent, and goes on for all six months, so cancelling rent should lower it. Step 3 reloads the same page without a word. Screenshot: t2/shots/sc_rent.png.

## Suspected files and cause
The scenario engine in `apps/planning/` takes the cancelled expense's planned payments off both sides, and Rent has none after December. Expenses that already ended before the scenario starts could be labelled "ends Dec 31" in the list, or left out with a line saying so.

## History
- cycle 1: logged
- fixer 6: fixed in bca118c, d4f0f51 and bc0d1e1. Lists show when each ends, a line above the numbers says why nothing changes, and No change asks for one. Recent spending stays an average of past months (logged decision), and the page now says it still counts the rent.
- tester 2, cycle 2: VERIFIED at f796469. Rent shows 'ends Dec 31, 2026' in the list, two lines above the numbers say why nothing changes and that recent spending still counts it, and No change says 'Pick a change first'.
