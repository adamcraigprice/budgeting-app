# ISSUE-201: I marked my card payment as a transfer, and its other half still counts as $560.64 of income
Status: VERIFIED
Severity: S1
Owner: fixer-money
Area: Transactions, Mark as a transfer / Not a transfer
Tester: 2, cycle 1
Rubric: 4, 2, 8

## Persona and goal
The owner pressed "Not a transfer" on the wrong row and wants to put it back.

## Steps to reproduce
1. demo@example.com, 1280 wide, light. Search `"CIBC Visa" december`, open the −$560.64 row of Dec 22 (BMO Student Chequing). It's a transfer, linked to "Payment Thank You" on the Visa.
2. Press "Not a transfer", confirm.
3. Press "Mark as a transfer". The page lists one possible other half, the exact match (same day, same amount), not selected.
4. Press the main button, "Mark as a transfer".

## Expected, and what happened
Expected: a single exact match is already picked (or the page asks "not linked: the $560.64 on your Visa stays income, is that right?"), so everything is as it was before step 2.
Happened, twice: "Marked as a transfer.", and only this half is one. "Payment Thank You" stays on the Visa as income, so December's income goes from $0.00 to $560.64 in the app and the database. Nothing warns, and /transactions/transfers/ then says "Nothing to check".
Two smaller things on the same path:
- "Not a transfer" says it "counts as spending again, and so does its linked other half". The other half is money in, so it becomes income, not spending.
- The option reads "2026-12-22 · CIBC Student Visa · Payment Thank You/paiement Merci · 560.64 CAD" (ISO date, see ISSUE-118).
Screenshot: t2/shots/re_mark.png.

## Suspected files and cause
`apps/transactions/views.py` `TransactionTransfer` and its form: the other half is optional with no initial value. The list of found transfers leaves the pair out once one side is already a transfer; a transfer without a partner that has one exact match in another account could be listed there.

## History
- cycle 1: logged
- fixer 6: fixed in d3b7748 and 85e6c9a. The nearest exact half is picked already, "None of these" can be picked and the message says the other half still counts, and "Not a transfer" says income for the money in.
- tester 2, cycle 2: VERIFIED at f796469. The exact half is picked already and says both are marked: totals go 1,484.81 / 0.00 income, 2,045.45 / 560.64 after unmarking, and back exactly. None of these warns that the other half still counts, and the unmark question says income for the money in.
