# ISSUE-315: I named the account, and the assistant proposed another one
Status: OPEN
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
