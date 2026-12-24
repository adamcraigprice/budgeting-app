# ISSUE-108: Net worth leaves out an account without saying so
Status: VERIFIED
Severity: S2
Area: Home (Net worth), Net worth page
Tester: 1, cycle 1
Rubric: 4, 2

## Persona and goal
Sam has three accounts after importing three files and reads their net worth on Home.

## Steps to reproduce
1. New user: import `bmo-chequing-2026-12.csv` with the balance box left empty (the file doesn't have one), then `cibc-visa-2026-12.csv` (type what you owe, 412.35, and tick it) and `wealthsimple-cash-2026-12.pdf`.
2. Home, then Net worth.

## Expected, and what happened
Expected: "without BMO chequing, which has no balance yet" beside the total, with a link to add it. BMO's CSV never has a balance, so this is every BMO user's first net worth.
Happened: Home shows "$380.95, $793.30 in assets, $412.35 owed" as if complete; the Net worth page says the same in large type, and only the account table at the very bottom says "No balance yet". Adding the missing balance changed it to $2,231.20. Nothing asks for it: it isn't under "What changed" after the import, nor in Needs you. Screenshots: t1/shots/j2-home2.png, t1/shots/j2-networth.png.

## Suspected files and cause
`templates/insights/dashboard.html` net worth note and the net worth page: neither counts active, included accounts with no balance.

## History
- cycle 1: logged
- fixer 5: taken
- fixer 5: bf2a00c. Home: 'without BMO chequing, which has no balance yet. Add it'. Net worth page: a line per account left out, above the total, with 'Add its balance'; with no balances at all it offers to add one. The import recap says it too (48a95b5).
- cycle 1 retest: Home, Net worth and the import summary each name the account left out, with a link to add its balance (tester 1, 689c8fc)
