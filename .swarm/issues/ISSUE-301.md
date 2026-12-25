# ISSUE-301: On a bad connection, a category change looks saved when it wasn't
Status: VERIFIED
Severity: S1
Owner: fixer-shell
Area: Transactions list, category picker on a row
Tester: 3, cycle 1
Rubric: 8, 9, 4

## Persona and goal
The owner fixes a category on the bus, sees the new one, and puts the phone away.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light.
1. Open /transactions/, turn the connection off.
2. On any row, change the category (Dining to Groceries). Wait 5 s.
3. Turn the connection on and reload.
4. The same with the server answering 500, then 403, to that request.

## Expected, and what happened
Expected: the picker goes back to the old category and a line on the row says it wasn't saved, with a way to try again.
Happened: all three times the picker kept showing the new category and nothing was said. After the reload the old one was back. The person never learns their change is gone. (When signed out in another tab it does the right thing: sign-in, then back.) Screenshots: t3/shots/j6a-0.png, j6b-500.png, j6b-403.png.

## Suspected files and cause
`templates/transactions/partials/transaction_row.html` line 11 sends the change with `hx-post`; nothing listens for `htmx:sendError`, `htmx:responseError` or `htmx:timeout` there. A handler shared by every htmx form outside the chat would cover other places too.

## History
- cycle 1: logged

## Also seen
- tester 2, cycle 1 (1280, light, twice): the same on a desktop with the request aborted, and with a 500. Steam Purchase showed Travel, nothing was said, and after a reload it was Entertainment. Screenshot: t2/shots/re_fail.png.
- fixer 7: a failed change (offline, no answer in 20 s, 4xx, 5xx) puts the picker back to what's saved, says so on the row and offers Try again (Reload it after a 403 or 404). Shared by every htmx form outside the chat (static/js/forms.js). Commit e7f98d5.

## Retest notes
- tester 3, retest on 09f0f74: offline, 500, 403 and a request that never arrives: the picker goes back to the saved category, the row says why, Try again saves it (checked after a reload each time). t3/shots/r2m.png.
