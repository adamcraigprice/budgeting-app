# ISSUE-921: On an older phone no form with typed text can be sent, sign-in included
Status: VERIFIED
Severity: S1
Owner: fixer-last
Area: Every form
Tester: release review for v1.6 (at b77e1c5)

## What happens and where
`static/js/forms.js:90` and `:46` call `AbortSignal.timeout`, which iOS 15 and older and Chrome before 103 don't have. It throws inside the `try`, so every press says "Copia didn't answer, so nothing was saved". Reproduced in Chromium by deleting the function: three presses, no request. `form.requestSubmit` (`:73`, `:99`) may be missing there too.

## Expected
Without either function, the form is sent the ordinary way, with no check first.

## History
- fixer-last: without `AbortSignal.timeout` or `requestSubmit` no form is asked for first: it goes the ordinary way, once per press. Same gap closed in chat.js (Enter, one-tap questions), palette.js (Sign out) and, for iOS 15.0 to 15.3, `showModal` in palette.js and drop.js. tests/test_browser.py runs sign-in, a purchase, a row picker, the chat and Sign out in Chromium with each function deleted and with both: 5 of 9 failed before. Nothing else in static/js is newer than Safari 15 and Chrome 100 without a fallback (0025171)
- release review: logged
- retest at febbe0d (orchestrator), in Chromium with one or both functions deleted: sign-in and a purchase pressed twice each send once and save one row. A real iOS 15 phone wasn't tried. VERIFIED.
