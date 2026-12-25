# ISSUE-328: "That form has expired" tells me to reload, which empties the form
Status: VERIFIED
Severity: S3
Owner: fixer-shell
Area: The expired form page
Tester: 3, cycle 1
Rubric: 8, 3

## Persona and goal
The owner sends a form whose security token no longer matches.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light. Open a form, fill it in, replace the `csrftoken` cookie, press Save.

## Expected, and what happened
Expected: "Go back and send it again", with a button that does it.
Happened: "Go back, reload the page and send it again." Reloading empties the form, while going back and sending again worked without it. The only button is Back to Home, which loses what was typed. Screenshot: t3/shots/j6c-2.png.

## Suspected files and cause
The CSRF failure template: wording, and a Back button.

## History
- cycle 1: logged
- fixer 7: "Go back and send it again" with a Go back button; the form came back filled in in Chromium. A page open over 10 minutes gets a fresh token before sending, so this page is rarer. Commit c53125f.

## Retest notes
- tester 3, retest on 09f0f74: a stale token: 'It was open too long, or you signed in again meanwhile, so nothing was saved', Go back brings the form back filled in, and Save adds it. t3/shots/rgm.png.
