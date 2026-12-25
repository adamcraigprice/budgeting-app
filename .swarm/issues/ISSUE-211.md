# ISSUE-211: I lose my place in the transactions list each time I sort a merchant or open a purchase
Status: OPEN
Severity: S2
Owner: fixer-money
Area: Transactions list
Tester: 2, cycle 1
Rubric: 8, 1

## Persona and goal
The owner works down a filtered month, fixing categories.

## Steps to reproduce
1. demo@example.com, 1280 wide, light, /transactions/?q=december. Scroll to Campus Pizza, near the bottom.
2. Change its category to Entertainment, then press "Also move 7 others from Campus Pizza".
3. Open the transaction and press "← All transactions" at the top.

## Expected, and what happened
Expected: the row stays where it was after step 2; step 3 goes back to the search I came from.
Happened, twice: step 2 reloads the page at the top (scrolled from 1480 to 0), so I hunt for my row again after every merchant. Step 3 opens /transactions/ without the search. The browser's Back button does keep it, but the link is the thing on the page.

## Suspected files and cause
"Also move" is a plain form post with a redirect (`templates/transactions/partials/transaction_row.html`); the category picker beside it uses htmx and stays put. A `#transaction-<id>` on the redirect would be enough. The back link on `transaction_detail.html` always points to the bare list, while the category form already carries a `next`.

## History
- cycle 1: logged
- fixer 6: fixed in c798291. "Also move" comes back to the same row, highlighted; a transaction's top link says "Back to your list" and goes to the search it was opened from, at its row.
- tester 2, cycle 2: reopened at f796469. See Retest notes.

## Retest notes
- tester 2, cycle 2 (f796469): "Also move" now stays on the row (works well), and opening then going back works. Still fails: the search is forgotten as soon as anything is done on the purchase. From /transactions/?q=december open Canadian Tire ("Back to your list"), then Edit and Save, or Edit and Cancel, or Change category and "Back to the transaction": the link is "All transactions" again and opens the full list at the top. The `?next=` on the detail page isn't passed on to the edit, category, one-off and transfer pages and back. (t2/bk.js)
