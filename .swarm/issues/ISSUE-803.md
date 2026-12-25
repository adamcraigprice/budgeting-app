# ISSUE-803: "I spent 14.50 on lunch" doesn't get the tool that adds a purchase, so it takes an extra round
Status: VERIFIED
Severity: S2
Owner: fixer-cards
Area: Assistant, speed
Tester: 4, retest
Rubric: 9, 1

## Persona and goal
The owner types the way they do: fast, with no dollar sign.

## Steps to reproduce
In a shell: `toolsets.tool_names(toolsets.candidates(question))` for each question, or count the calls live.

## Expected, and what happened
Expected: the tool is there at the first step for the assistant's most common request.
Happened: it is missing for "i spent 14.50 on lunch", "i spent 14.50 on lunch with my credit card", "spent 20 at walmart", "bought groceries for 45 on my visa", "paid 12 for parking", "coffee 4 on my credit card" and "add lunch 14.50". "I paid $14.50 cash for lunch" has it. The model has to call use_tools first, one more request each time: the lunch question took 17 s and 4 calls live in cycle 1 (older code).
The same for "cancel netflix" and "i cancelled spotify" (no end_plan_item), and "what did i buy on dec 18" and "how much did i spend on my dog" (no find_transactions).

## Suspected files and cause
`apps/ai/toolsets.py`, group "entries": the words need a "$" after I paid, spent or bought, and don't match without "I". Accept a bare number, add "cancel" to the plan_items words, and "what did I buy" to the transactions ones.

## History
- tester 4, second retest at 0ea0023 with fake answers, no live AI: every wording in the ticket picks its tool at the first step. 24 ordinary questions and plans ("how much did i spend on 3 trips", "did i cancel netflix", "can i spend 50 on shoes") do not bring add_transaction. All 15 toolsets fit alone (the largest, transactions, 5,457 of 6,500 estimated tokens). Not in the ticket and still missed at the first step: "put 60 for gas", "2 coffees 9.50"; use_tools is there for those.
- fixer-cards: retest of cycle 1: all the ticket's sentences pick their tool at the first step; questions and plans with a number don't bring add_transaction (ce237e3)
- retest of cycle 1: logged at a273b3f, found with fake model answers
