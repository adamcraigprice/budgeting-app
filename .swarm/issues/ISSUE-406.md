# ISSUE-406: The assistant states things about my money that are wrong, and nothing catches it
Status: VERIFIED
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
- fixer-ai, b9a5d7d: budgets, subscriptions, runway, accounts and averages reach the AI as finished sentences, each figure and date already beside its own name ("Spotify: $11.99 a month, next on Jan 8"), so there is nothing to join up. Live, one run each: "where do i spend the most money", "what subscriptions do i have", "why is dining so high", "how long will my money last" and the Groceries button were all right. Three eval cases added. No temperature is set: Python wording settled it, and not every provider's models take one.
- fixer-ai, b9a5d7d: at fixer-money's request, the averages in the AI's income and expenses are now the runway page's own (planning/runway.py spending), so a month still going never counts (ISSUE-102). A test compares the two.
- tester 4, retest at a273b3f with fake answers, no live AI: budgets, subscriptions, runway and accounts come as finished lines and each one matches the database (Spotify Jan 8, Netflix Jan 15; only Groceries over). One line is still misleading: ISSUE-804.
Live check: "what subscriptions do i have", expect Spotify next on Jan 8 and Netflix on Jan 15
Live check: "where do i spend the most money", expect Rent first, and nothing but Groceries called over budget
- live, Dec 28 at 5619914, GLM-5.4 (orchestrator): Spotify next on Jan 8 and Netflix on Jan 15; Rent first at $780.00, 52.5%, and no budget called over that is not. Every amount matches the database. VERIFIED.
