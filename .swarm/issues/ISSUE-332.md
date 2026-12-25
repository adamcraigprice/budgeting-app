# ISSUE-332: A purchase I just confirmed is flagged as a possible duplicate of itself
Status: VERIFIED
Severity: S3
Owner: fixer-cards
Area: AI proposals, chat
Tester: 3, cycle 1
Rubric: 4, 3

## Persona and goal
The owner confirms a purchase and reads the card again.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light. Ask "I paid $9.35 cash for lunch today at Bao Corner", confirm, then open the chat again.

## Expected, and what happened
Expected: a confirmed card just says it's done.
Happened: under "Confirmed" it says "That account already has a transaction for this amount on this day. Reject this if it's the same one." The transaction it found is the one it just added, and there is nothing left to reject.

## Suspected files and cause
`apps/ai/kinds/transactions.py` `preview()`, about line 215: the check runs each time the card is drawn. Only add the note while the proposal is waiting.

## History
- fixer-cards: cycle 1: the note is a warning shown only while it waits (bdcff9e)
- cycle 1: logged

## Retest notes
- tester 3, retest on 09f0f74: after confirming, the card says Confirmed and nothing about a duplicate, also when the chat is opened again. t3/shots/rhm.png.
