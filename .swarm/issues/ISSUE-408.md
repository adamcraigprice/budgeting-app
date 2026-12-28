# ISSUE-408: "How much is in my BMO account" gets a list of accounts and a question back
Status: VERIFIED
Severity: S2
Owner: fixer-ai
Area: Assistant, accounts
Tester: 4, cycle 1
Rubric: 5, 1

## Persona and goal
The owner has one BMO chequing account and types its bank.

## Steps to reproduce
demo@example.com as seeded, new chat: "how much is in my bmo account" (2 runs).

## Expected, and what happened
Expected: "$2,449.36 in BMO Student Chequing" (and US$373.74 in the BMO US Dollar account).
Happened, 2 of 2: "The app doesn't show bank names on your accounts, so I can't tell which one is BMO", all five balances, then "Which of these is your BMO account?" and the investment disclaimer. The app shows the bank on every page, so the reason given isn't true either. "how much is in my cibc visa" worked, because there is only one credit card. Screenshot: t4/shots/k-bmo.png.

## Suspected files and cause
Account names never reach the AI (keep that), but docs/decisions.md 2026-12-24 "The user's words for an account are matched in Python" already solves it: `accounts_called()` in `apps/banking/lookup.py` is used by `find_transactions` and the transfer tool, not by `get_accounts`. Give `get_accounts` the same optional `account` argument. ISSUE-315 is the same gap in adding a purchase.

## History
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- fixer-ai, 3eb23bb: get_accounts takes the person's words for an account or a bank and returns only those balances. Live: before 0 of 2, after 2 of 2 ($2,449.36 and $373.74 USD), 6.6 and 7.5 s. The answer names them by type until ISSUE-407 lands. The investment note no longer shows under "holding". Eval case balance-of-named-account.
- fixer-ai, a07992d: answers about one account now use its name too ("Your BMO Student Chequing has $2,449.36").
- tester 4, retest at a273b3f with fake answers, no live AI: "bmo" and "my bmo account" return just the two BMO balances, "cibc" the card, "tangerine" a plain error. The page shows the accounts' names; what is sent has none.
Live check: "how much is in my bmo account", expect BMO Student Chequing $2,449.36 and BMO US Dollar Account $373.74 USD, no question back
- live, Dec 28 at 5619914, GLM-5.4 (orchestrator): "your chequing holds $2,449.36 and your savings holds $373.74 USD", 7.0 s, no question back. VERIFIED.
