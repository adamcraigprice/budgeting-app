# ISSUE-314: If the connection drops on Save, going back loses everything I typed
Status: OPEN
Severity: S2
Owner: fixer-shell
Area: Any form
Tester: 3, cycle 1
Rubric: 8, 10

## Persona and goal
The owner saves a transaction as the bus enters a tunnel.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light, Chromium.
1. Fill in /transactions/new/. Turn the connection off and press Save.
2. The browser's "No internet" page shows. Turn the connection on and press Back.

## Expected, and what happened
Expected: the form stays, with "No connection, nothing was saved. Try again".
Happened: the browser's own error page replaces the app, and Back goes to the page before the form, so what was typed is gone. Only the browser's reload works: it sends the form again. Script: t3/j6a.js.

## Suspected files and cause
Plain form posts. A small submit check in `static/js/layout.js` (`navigator.onLine` is false: stop the submit and say so next to the button) catches the common case. It belongs with ISSUE-302's submit handler.

## History
- cycle 1: logged
- fixer 7: Save with no connection stays on the page with what was typed and says nothing was saved (forms.js). A connection that drops after sending still shows the browser's own page, but its reload can't save twice any more (302). Commit 48f508d.

## Retest notes
- tester 3, retest on 09f0f74: the ticket's steps pass (offline: transaction, goal, trip, account, fund and budget stay filled in and say so). Still fails when the phone shows a signal but the request never arrives (navigator.onLine is true, POST times out), which is the usual bus case: transaction, goal, trip and account all end on the browser's error page, and Back then lands before the form with everything typed gone (t3/r1.js never, r1d.js). The browser's reload is still the only way out. forms.js already has the right words (NO_ANSWER); a short check before sending, as checkFirst does for an old page, would keep the form. Suggest S3 for what's left.
