# ISSUE-315: I named the account, and the assistant proposed another one
Status: VERIFIED
Severity: S2
Owner: fixer-ai
Area: Chat, adding a purchase
Tester: 3, cycle 1
Rubric: 5, 1, 4

## Persona and goal
The owner tells the assistant what they paid, and from which account, using the name the app shows.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light, real model (GLM-5.4).
1. Ask: "I paid $9.35 cash for lunch today at Bao Corner, from Wealthsimple Cash".
2. In a new chat: "I spent $4.10 on a bagel today, paid from my Wealthsimple Cash account".

## Expected, and what happened
Expected: both proposed on Wealthsimple Cash, an account that exists under exactly that name.
Happened: (1) a proposal on BMO Student Chequing, with "your Chequing account, which I took to be Wealthsimple Cash". One tap on Confirm puts it in the wrong account. (2) "I don't see an account labelled Wealthsimple Cash", then a list of "Chequing, Savings, Savings" with balances instead of names, and no proposal. Screenshots: t3/shots/j6p-0.png, j6q.png.

## Suspected files and cause
The AI never sees account names (by design, keep that). `apps/banking/lookup.py` `accounts_called()` already matches the person's own words in Python, but `apps/ai/kinds/transactions.py` only uses it for transfers. Let the add-a-transaction tool take the words the person used and match them the same way, and refuse to guess when nothing matches.

## History
- cycle 1: logged

## Also seen
- tester 4, cycle 1 (1280, light): "log 4.25 coffee today from my bmo account" (GLM-5.4): 47 s, 5 calls, $0.04, then "the one with a balance of 2449.36 or the one with 1200.00?". Answering "no, 5.25" gets the same question again (18 s). Asking for a balance by bank name is ISSUE-408.
- fixer-ai, 3eb23bb: the propose tools for a transaction, a balance and an account take the person's own words, matched in Python (exact name first, archived ones and, for purchases, investments left out); none or several is a question, a linked account says so. Live: before 0 of 2 (one on the wrong account); after 2 of 2 on Wealthsimple Cash, 9.4 and 11.6 s, one tool call. Eval cases lunch-from-account and account-not-found.

## Retest notes
- tester 3, retest on 09f0f74: with a stand-in AI that passes on 'Wealthsimple Cash', the proposal and the saved purchase are on Wealthsimple Cash, not BMO. No live calls this time, so the real model's own part rests on the fixer's 2 of 2.
