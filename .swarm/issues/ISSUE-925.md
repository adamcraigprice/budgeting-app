# ISSUE-925: No test runs forms.js or back.js
Status: VERIFIED
Severity: S3
Owner: fixer-last
Area: Tests
Tester: release review for v1.6 (at b77e1c5)

## What happens and where
The Python tests only check that `forms.js` is linked, so 921 went unseen.

## Expected
A small browser test, skipped where Playwright isn't installed, or the nearest thing the project already has.

## History
- fixer-last: tests/test_browser.py, 19 tests in about 15 s: forms.js and back.js in Chromium against pytest-django's live server, with the Playwright already in requirements-dev.txt and `chromium_path()` from the showcase script. Older browsers (921), a second press, offline, a dead signal, an ended session, Back and Close over the search box, a wide page. Breaking each behaviour in the script makes a test fail. Skipped without Playwright or Chromium. dock.js and the htmx half of forms.js (notes after a failed row change) are only partly covered (febbe0d)
- release review: logged
- retest at febbe0d (orchestrator): 19 tests run the page's own scripts in Chromium. VERIFIED.
