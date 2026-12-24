# ISSUE-406: The assistant states things about my money that are wrong, and nothing catches it
Status: IN_PROGRESS
Severity: S1
Owner: fixer-ai
Area: Assistant
Tester: 4, cycle 1
Rubric: 4, 5

## Persona and goal
The owner trusts a sentence that sounds sure.

## Steps to reproduce
demo@example.com, new chat each time:
1. "where do i spend the most money" (3 runs)
2. "what subscriptions do i have" (3 runs, one as "what subs am i paying for")
3. "why is dining so high" (1 run)

## Expected, and what happened
Expected: facts as the tools gave them.
Happened:
1. 1 of 3: "Rent and groceries are also the two categories over budget this month." Rent has no budget. The app's list said Entertainment and Groceries.
2. 1 of 3: "Spotify ... next payment 2027-01-15". It's Jan 8; Jan 15 is Netflix's date, from the line above.
3. "Tim Hortons and Starbucks, roughly one a day": it was 12 in 24 days. And "I can propose a weekly or monthly Dining budget, or move the coffee purchases into their own category": there is a $200.00 Dining budget, and Coffee already is its own category.
The amounts were nearly always right, because the app checks those. Nothing checks dates and "over budget" claims.

## Suspected files and cause
`chat.unverified_numbers()` looks at amounts, and any date in the tool results passes, even beside the wrong merchant. Ideas: give the model fewer things to join up. In `financial_profile`, send each budget with its amount, spent and over or not, instead of a bare list of names under "over"; have the subscriptions tool return a ready line per item ("Spotify: $11.99 a month, next on Jan 8"). Ready-made text also settles ISSUE-409. No temperature is sent to the provider (nothing in apps/ai sets one): a low one would make answers steadier. Add these three questions to the AI eval.

## History
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
