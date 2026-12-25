# ISSUE-211: I lose my place in the transactions list each time I sort a merchant or open a purchase
Status: VERIFIED
Severity: S2
Owner: fixer-small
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
- tester 2, cycle 3: reopened at 1705d6a. See Retest notes.
- tester 2, cycle 3 retest: VERIFIED at 7e5c422. Deleting a label from an e-transfer's page, cancelled and confirmed, with and without a search, comes back to the e-transfer, and its link back to the search is kept. Deleting from the Labels page still ends there (t2/r3a.js).

## Retest notes
- tester 2, cycle 2 (f796469): "Also move" now stays on the row (works well), and opening then going back works. Still fails: the search is forgotten as soon as anything is done on the purchase. From /transactions/?q=december open Canadian Tire ("Back to your list"), then Edit and Save, or Edit and Cancel, or Change category and "Back to the transaction": the link is "All transactions" again and opens the full list at the top. The `?next=` on the detail page isn't passed on to the edit, category, one-off and transfer pages and back. (t2/bk.js)
- fixer 6: fixed in 8109263. A purchase opened from a search still leads back to it after Save or Cancel on its edit, category, one-off, transfer, contribution room and label pages, and deleting goes to that search.
- tester 2, cycle 3 (1705d6a): Edit, category, one-off, transfer (mark, unmark, change the linked half) and naming or renaming a label all keep the search, saved and cancelled, also from page 2 and after a mistake in the form; the link lands on the row. One path is left: on a labelled e-transfer opened from a search, "delete it" opens /labels/<id>/delete/, and both Cancel and Delete end on the Labels page instead of the e-transfer. Tried once each (t2/r211c.js), and Cancel a second time on another run (t2/r211b.js).
- fixer 7: fixed in 9528242. Cancel and Delete on a label's delete page come back to the e-transfer, with its search.
