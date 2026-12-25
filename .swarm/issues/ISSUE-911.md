# ISSUE-911: The same file uploaded to a second account copies its balance there
Status: VERIFIED
Severity: S1
Owner: fixer-imports
Area: Import review
Tester: release review for v1.6 (reproduced at b77e1c5)

## What happens and where
`apps/imports/balances.py:98` and `:126`: a file already imported into another account starts with its rows unticked, but its closing balance stays ticked. A Wealthsimple CSV into One, then into Two, review untouched: "Updated 1 balance", Two gets One's $2,825.66 and net worth reads $5,651.32. `test_a_file_already_in_another_account_starts_unticked` checks only the rows.

## Expected
The balance starts unticked too when `batch.elsewhere` is set (`offers()` loads its own batch objects).

## History
- release review: logged
- fixer 9: started
- fixer 9: landed 02f8979. The balance starts unticked when the file is already in another account, and the note says so ('its rows and its balance start unticked'). Also stopped: a counted balance no longer includes that file's unticked rows, and when nothing is ticked the file is set aside (discarded) instead of confirmed, so the account doesn't take its last 4 digits, isn't tracked as covered to its end date, and doesn't get the next file like it. The upload form asks for no opening balance, so nothing there. Tests: test_balances.py, 3 new. 1,017 passed.
- retest at d0bee25 (orchestrator), the reviewer's steps through the pages: the second account's review has 0 of 6 boxes ticked, submitting it untouched adds no rows and no balance, net worth $2,825.66. VERIFIED.
