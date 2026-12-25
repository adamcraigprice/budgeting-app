# ISSUE-503: A new person's savings rate is "-837.8%", worked out from three days of November
Status: VERIFIED
Severity: S2
Area: Trends, monthly summary
Tester: 1, cycle 1
Owner: fixer-money
Rubric: 4, 1

## Persona and goal
Someone new imports December's statements, which start on Nov 28, and opens Trends.

## Steps to reproduce
1. New user: import `bmo-chequing-2026-12.csv`, `cibc-visa-2026-12.csv` and `wealthsimple-cash-2026-12.pdf`. 1280 wide, light.
2. Spending, Trends. Then let the daily job run (I called `cron.monthly_summary`), and open Home.

## Expected, and what happened
Expected: the rule ISSUE-102 brought in, that a month the transactions don't cover isn't counted. The same page says so for month over month: "there's no full November to compare it with".
Happened:
- "Savings rate: Income left after spending. Over these 12 months: -837.8%." It is November alone: $2.67 of interest against $25.04 spent in three days. December has no income yet, so it has no rate. The figure also has a hyphen where the rest of the app writes −.
- Home says "Your November 2026 summary is ready", and it's about those three days: "You spent $25.04 in November", "What to watch: You spent $22.37 more than came in". It's the first thing the app ever writes for this person.
Screenshots: t1/shots/a8-trends.png, t1/shots/a11-read0.png.

## Suspected files and cause
`apps/insights/trends.py` `savings_rate()` and `apps/insights/summaries.py` `due_months()` (starts at the first transaction's month) don't ask `apps/transactions/coverage.py` `covers()`.

## History
- cycle 1 retest: logged
- fixer 6: landed in 1cb12df, ready to retest: no savings rate for a month the transactions only cover the end of (Trends and the summary), and that month's summary says which days it covers and concludes nothing. QUESTION for the owner: skip the first month's summary when the transactions start after the 7th? yes/no. Proposal: yes. It would change the logged decision "Monthly summaries" (2026-10-28), "every month from the first transaction's month".
- cycle 1 retest 2: the landed parts work, as a new person at 390 with transactions from Nov 28: Trends shows no rate and says why; November's summary says it only covers Nov 28 to Nov 30, 'too short a time to say how a month goes', and draws no conclusion. It's still the first 'summary is ready' a new person gets, which is the owner's question (tester 1, 9528242)
- owner's answer, Dec 25: yes. No monthly summary for a first month whose transactions start after the 7th
- fixer 6: 188653a: a first month whose transactions start after the 7th gets no monthly summary (the cron writes none, Home and Insights show none; importing older statements brings it). Summaries already written stay.
- retest at 1f9f8ca (orchestrator), transactions from Nov 28: no summary is due, and Insights says the first one arrives after a full month. VERIFIED.
