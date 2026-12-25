# ISSUE-807: Two things at the same price in one message: only the first is proposed
Status: VERIFIED
Severity: S2
Owner: fixer-last
Area: Assistant, purchases
Tester: 4, second retest
Rubric: 4, 5

## Persona and goal
A student who types the day's purchases in one go: "tea 3 and bus 3 on my card".

## Steps to reproduce
1. Have the model call add_transaction twice in one answer: Tea $3.00 and Bus $3.00, same account and day.
2. Look at the card.

Control: Snack $8.00 and Taxi $12.00 in one answer give a card with both.

## Expected, and what happened
Expected: two purchases on the card.

Happened: only Tea. The second call gets the error "You already proposed this transaction in this answer. Propose each one once; for two alike, propose their total." The card says nothing about Bus, so whether the user hears of it depends on the AI's sentence. Following the advice would make one $6.00 purchase at one shop. What a real model does with the error was not tried. Screenshot: t4/shots/r807.png.

## Suspected files and cause
`apps/ai/kinds/transactions.py`, `AddTransaction.check_draft`: it compares `row.merchant_key`, which is only filled in by `Transaction.fill_in()` on save. On an unsaved draft it is blank (checked for Tea and Bus), so any two purchases with the same account, day and amount look the same.

## History
- tester 4, last retest at ff2598a with fake answers, no live AI: two purchases at $3.00 in one answer give one card with both and Confirm all 2 (page, 1280 and 390); one double click on it made exactly two rows each time. The same thing twice is still refused, also when only the capitals differ, and a third purchase at that price beside it is still proposed. Screenshots t4/shots/r807-fixed-1280.png and -390.png.
- fixer-last: the repeat check compares the place itself (cleaned like merchant rules do), not the key an unsaved row lacks; tea and bus are both proposed, a true repeat is still refused (3b4605c)
- logged at 0ea0023, found with fake model answers, no live AI
