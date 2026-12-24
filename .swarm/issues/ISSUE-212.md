# ISSUE-212: "What if I cancel Rent" says it saves $0.00, and doesn't say why
Status: OPEN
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
