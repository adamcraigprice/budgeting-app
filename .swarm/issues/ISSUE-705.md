# ISSUE-705: Import review: with a dead signal, pressing Import loses every category and tick I chose
Status: VERIFIED
Severity: S3
Owner: fixer-last
Area: Import review
Tester: 3, phone 390 x 844 with touch, on 7e5c422
Rubric: errors keep what the person did and say what to do next

## Persona and goal
A student on the bus has gone through a statement's rows and presses Import.

## Steps to reproduce
1. Upload a CSV with 4 rows and press Review.
2. Set two categories (Health, Travel) and untick one row.
3. Let the phone show a signal while requests time out (`navigator.onLine` is true, the POST is aborted with `timedout`), then press Import.
4. With the connection back, open the same review again.

Happened 2 times out of 2 (`t3/s5.js`, `t3/s7.js abort`). In the first run I used Back, which went to /imports/new/ rather than the review.

## Expected, and what happened
Expected: as on the other forms since 314: the page stays, says "Copia didn't answer, so nothing was saved", and a second press imports.
Happened: the browser's error page, with no check first (0 HEAD requests). Nothing was imported. The review opens again with all 4 rows ticked and back on "Other", so the choices have to be made again.
A slow answer (6 s) is fine: 3 presses, one POST, the 3 ticked rows imported once.

## Suspected files and cause
`static/js/forms.js`, `hasTypedText()`: it only looks at text fields, so a form of pickers and ticks is sent without `reachFirst()`. Counting a select or tick that differs from its default (`defaultSelected`, `defaultChecked`) would cover this form.

## History
- fixer-last: the review form has `data-keep-picks`, which asks for the same check as typed text. Tried at 390 x 844 with every request dropped: 1 HEAD, 0 POST, the note, picks kept; then a second press imported the 3 ticked rows (`t7/picks.js`). To retest, drop all requests: `s7.js abort` drops only POSTs, so the check is answered and the form goes (d7c7b0a)
- retest: logged

## Retest notes
- tester 3, retest on ff2598a: 390 with touch, two categories and one tick changed on the review. Every request dropped, once by aborting and once by hanging: 1 HEAD, 0 POST, the note, page and picks stay; the next press imported the 3 ticked rows once, with the picked categories. Normal and 3 s save on the first press; at 6 s the first press says so and the next imports once. Four presses in a row never sent a second POST.
