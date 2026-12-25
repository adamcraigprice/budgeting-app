# ISSUE-601: Monthly summaries call a coffee shop, a grocery store and a shawarma place a "New recurring charge"
Status: VERIFIED
Severity: S2
Area: Monthly summary, Insights
Tester: 2, cycle 3 (1705d6a)
Owner: fixer-small
Rubric: 4, 1

## Persona and goal
Someone who checks every figure opens their monthly summaries to see what changed.

## Steps to reproduce
1. `demo@example.com`, 1280 wide, light. Have the daily job write the year's summaries (I called `summaries.generate`).
2. Insights, then open the April, June and October 2026 summaries. Read "What to watch".

## Expected
Something called a new recurring charge is a bill or a subscription: a thing that will be charged again by itself.

## Actual
- April: "New recurring charge: Starbucks, $5.62."
- June: "New recurring charge: No Frills, $57.63." and "New recurring charge: Tim Hortons, $2.76."
- October: "New recurring charge: Lazeez Shawarma, $25.31." The visits were Oct 18 ($27.92), Oct 23 ($26.33) and Oct 30 ($25.31), 5 and 7 days apart.

Four of the year's six "new recurring" lines are ordinary shopping (the other two, Presto Autoload and Fade Studio in May, are fair). It's stated as a fact, stays in the saved summary for good, and Bills listed none of the four when I looked (at f796469). Same result on two runs, at f796469 and 1705d6a. Screenshot: t2/shots/sum_2026-10.png.

## Suspected cause
`apps/insights/summaries.py` `_recurring()` writes every unconfirmed candidate from `recurring.audit(user, month.end)` as "New recurring charge". `apps/planning/recurring.py` accepts a weekly run from 3 charges 5 to 9 days apart within 10% or $2, which three visits to the same shop often meet.

The detection rule itself is logged (decisions, 2026-10-26, "Recurring expense detection and the subscription audit"), and so is listing new recurring charges in the summary. The same decision says detection only suggests. So without changing the rule, the summary could say "Looks like a regular charge" with a link to Bills to confirm or dismiss, or leave out weekly runs in Dining and Groceries. Asking for more than 3 weekly charges would change the decision and needs the owner.

## History
- tester 2, cycle 3: logged
- fixer 7: fixed in 8f3471e. A guess says "Looks like a regular charge: Starbucks, about $5.62 a week", in the summary and the insight cards; the AI's data marks it `confirmed: false`. Summaries already written keep their old text.
- tester 2, cycle 3 retest: VERIFIED at 7e5c422. Newly written April, May, June and October summaries say "Looks like a regular charge: Starbucks, about $5.62 every 2 weeks"; a made-up bakery visited three Thursdays gives the same wording on the insight card ("If it's a bill, confirm it... If not, dismiss it") and waits under Detected on Bills. Once confirmed it's listed as a bill and the card goes. A price rise on Netflix, a confirmed bill, stays firm: "Netflix went up from $18.99 to $20.99" (t2/r3b.js, r3c.js).
