# ISSUE-328: "That form has expired" tells me to reload, which empties the form
Status: READY_FOR_RETEST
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
