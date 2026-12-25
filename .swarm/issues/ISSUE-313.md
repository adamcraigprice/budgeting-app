# ISSUE-313: After half an hour away, Save sends me to sign-in and my form is gone
Status: VERIFIED
Severity: S2
Owner: fixer-shell
Area: Any form after the session ends
Tester: 3, cycle 1
Rubric: 8, 3

## Persona and goal
The owner starts adding a transaction, gets off the bus, and presses Save an hour later.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light.
1. /transactions/new/, fill it in. Let the session end (cookies cleared).
2. Press Save, then sign in.

## Expected, and what happened
Expected (signing in again is by design): the sign-in page says "You were away for a while, so you're signed out. What you just typed wasn't saved", and ideally the form comes back filled in.
Happened: a bare sign-in page with no reason. After signing in the form is there but empty. Nothing says that nothing was saved. Screenshots: t3/shots/j6c-0.png, j6c-1.png.

## Suspected files and cause
The login redirect carries only `next`. Any cure must not keep what was typed on the device after sign-out (decision: pages are `no-store`). A reason on the sign-in page, and a notice just before the 30 minutes end while a form has unsaved text, stay within that.

## History
- cycle 1: logged
- fixer 7: the sign-in page says "You were signed out, so what you just sent wasn't saved" and leads back to the page the form was on. When the page has been open over 10 minutes (as after a real half hour away), Save asks the server first: signed out, the form stays filled in with a link to sign in in a new tab, and Save then works. Nothing typed is stored (no-store decision kept). To retest the second part without waiting, move the page's clock forward (t7/away.js); clearing cookies on a fresh page shows the first part. Commit c53125f.

## Retest notes
- tester 3, retest on 09f0f74: session gone on a fresh page: sign-in says 'You were signed out, so what you just sent wasn't saved'. On a page an hour old: Save keeps the form, says so, and after signing in in the other tab Save adds it. t3/shots/rgm.png. Not checked in the app added to a Home Screen, where a new tab may behave differently.
