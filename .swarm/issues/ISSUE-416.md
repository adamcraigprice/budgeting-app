# ISSUE-416: "I paid $14.50 cash for lunch" isn't recorded: it asks which account, then has me start over
Status: READY_FOR_RETEST
Severity: S2
Owner: fixer-cards
Area: Assistant, adding a purchase
Tester: 4, cycle 1
Rubric: 1, 5

## Persona and goal
The owner, right after paying. The example the assistant is meant for.

## Steps to reproduce
demo@example.com (no cash account), new chat:
1. "I paid $14.50 cash for lunch" (2 runs)
2. Answer "cash". In the other run, answer "no, $16".

## Expected, and what happened
Expected: one card. If there's nowhere for cash yet, the card adds the Cash account and the lunch together.
Happened, 2 of 2: 16 and 22 s to be asked which of "Chequing (CAD) with balance 2449.36 / Chequing (CAD) with balance 1200.00 / Savings ..." it came out of, though it was cash. After "cash" (another 17 s): a card for an empty account only, and "Once you confirm it, tell me and I'll propose the $14.50 lunch". So three messages, two cards and about 50 s for one lunch. "no, $16" was understood, but asked the same question again. Screenshots: t4/shots/ch-0.png, cj-0.png, cj-1.png.

## Suspected files and cause
`apps/ai/kinds/transactions.py` `AddTransaction.parse`: `usual_account()` is None with several accounts, and the error text tells the model to list the accounts and offer one for cash. When the person says "cash" and there's no cash account, let one proposal create both. Whether the app should have a Cash account by default is on the owner's list (ISSUE-323).

## History
- fixer-cards: cycle 1: with nowhere for cash, one card adds a Cash account and the purchase; Tweak can pick another account (64b3c84). Not tried live: whether the model says "cash" at once
- triage: when the person says cash and there is no cash account, one card that creates both is fine: they confirm it
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
