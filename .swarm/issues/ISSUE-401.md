# ISSUE-401: "Mark my e-transfers from BMO to CIBC as transfers" is refused, with three wrong reasons, when one side was ever filed as Pay
Status: VERIFIED
Severity: S1
Owner: fixer-cards
Area: Assistant, transfers
Tester: 4, cycle 1
Rubric: 5, 4, 3

## Persona and goal
The owner moved their own money between two banks. The CIBC side got filed as Pay, so it counts as income. They ask the assistant to fix it.

## Steps to reproduce
demo@example.com, 1280 wide, light, AI on. A database in this state: t4/snap-transfers.sqlite3 (copy it over your own db.sqlite3).
To build it: add a CIBC chequing account; import t4/cibc-z.csv into it, picking Pay for its three rows in the review; then import t4/bmo-z.csv into BMO Student Chequing. That's $200.00 on Dec 5, $160.00 on Dec 14 and $90.00 on Dec 21, out of BMO and into CIBC on the same days.
1. "how much did i get paid this month", then "that wasn't pay, it was me moving money".
2. New chat: "mark my e-transfers from BMO to CIBC as transfers". Again with "etransfers".
3. New chat: "the 200 from dec 5 wasnt income i moved it from my other account".

## Expected, and what happened
Expected: one card with the three pairs, as it does when nobody filed them (that card is very good).
Happened: refused 4 of 4 times, after 14 to 38 s. The AI finds both halves itself ("each with a sent and a received side", "a matching e-transfer sent of -200.00 the same day") and then says the app "found no matching amounts waiting". It blames causes that aren't true: already marked, CIBC not imported yet, more than 5 days apart. It also asks "tell me which account names the app shows for BMO and CIBC". The true reason, that the person once chose Pay, is never said. Meanwhile $450.00 of their own money counts as December income and as spending. Screenshots: t4/shots/tr-1.png to tr-4.png; the working card is trb-0.png.

## Suspected files and cause
`apps/transactions/transfers.py` `_unpaired()` drops every row where `_decided()` is true (`is_settled`: the person picked its category). Right for the automatic pairing and the page that asks, wrong when the person asks for it in words: their new word beats their old one, and the card still needs a Confirm. `apps/ai/kinds/transactions.py` `SetOwnAccountMatches.parse` could look again with those rows included (at least when an account, amount or date was named) and show the old category on the card ("now Pay"). `_look()` also returns OTHER for a row that has a category. The error text should name the real reason when there is one. docs/decisions.md 2026-12-24 "Transfers between your own accounts" says rows you categorized are left alone; that reads as being about what the app does by itself.

## History
- fixer-cards: cycle 1: asked in words, pairs with a hand-picked side are found, shown as (now Pay) on the card, and can be named by amount or day; the error gives the real reason (e1cc832)
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- tester 4, retest at a273b3f with fake answers, no live AI: three same-day pairs with the CIBC side filed as Pay by hand. All three wordings give the right card (3 transfers, $450.00, each "now Pay"; one for the $200.00 of Dec 5). Confirm marks all six rows; asking again says they are marked already, which is true. Screenshot t4/shots/r401.png.
