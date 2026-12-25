# ISSUE-417: Ending Netflix says "13 payments, $246.87, in the year after"
Status: VERIFIED
Severity: S2
Owner: fixer-cards
Area: Assistant, proposal cards
Tester: 4, cycle 1
Rubric: 4

## Persona and goal
The owner cancels a subscription and reads what it saves.

## Steps to reproduce
demo@example.com, Dec 24: "cancel netflix" (I sent it with two other changes). Look at the card "End the expense Netflix: last day Jan 14, 2027".

## Expected, and what happened
Expected: 12 payments, $227.88 ($18.99 x 12), which is what the same card says for Spotify (12 payments, $143.88).
Happened: "13 payments, $246.87, in the year after", and the AI repeats it. It counts Jan 15, 2027 and Jan 15, 2028. It happens whenever the last day is the day before a payment, which is the day the app picks. Screenshot: t4/shots/cj-5.png.

## Suspected files and cause
`apps/ai/kinds/planning.py`, end preview, lines 540 to 542: `window = after + timedelta(days=365)` and `dates_between` includes both ends, so it's 366 days. Use 364, or a year less a day.

## History
- fixer-cards: cycle 1: the year after is 12 months, not a day more (3b243e0)
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- tester 4, retest at a273b3f with fake answers, no live AI: "12 payments, $227.88, in the year after". Screenshot t4/shots/r417.png.
