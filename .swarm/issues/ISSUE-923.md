# ISSUE-923: On a phone, Ask in the search box can do nothing when no chat takes the question
Status: VERIFIED
Severity: S3
Owner: fixer-last
Area: Search, assistant
Tester: release review for v1.6 (at b77e1c5)

## What happens and where
`palette.js:79-82` with `back.js:29-31`: closing the dialog schedules `history.back()`, which cancels the page change just started (0.4 s server answer).

## Expected
The question arrives.

## History
- fixer-last: the box keeps its step in the history while the page changes to the chat (palette.js `askTyped`), so nothing cancels it. tests/test_browser.py asks from the setup chat on a phone-sized Chromium with the answer held 0.4 s: it stayed on the setup page before, now the question arrives typed in, and Back needs one press (89ff298)
- release review: logged
- retest at febbe0d (orchestrator): its browser test passes. VERIFIED.
