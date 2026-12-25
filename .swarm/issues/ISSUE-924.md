# ISSUE-924: Cancel on the 2FA page keeps its spinner after the wait is given up
Status: VERIFIED
Severity: S3
Owner: fixer-last
Area: Sign-in
Tester: release review for v1.6 (at b77e1c5)

## What happens and where
`forms.js:132`: `idle()` only clears buttons inside the form; Cancel on `templates/mfa/authenticate.html` sits outside it.

## Expected
Loop over `form.elements`.

## History
- fixer-last: `idle()` goes through `form.elements`, so a button outside its form is cleared too. tests/test_browser.py signs in with 2FA on, presses Cancel, stops the page change and moves the clock on: the spinner stayed before, now it ends (914aed5)
- release review: logged
- retest at febbe0d (orchestrator): its browser test passes. VERIFIED.
