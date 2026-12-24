# ISSUE-314: If the connection drops on Save, going back loses everything I typed
Status: READY_FOR_RETEST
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
