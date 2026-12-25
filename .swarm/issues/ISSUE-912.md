# ISSUE-912: The first or last pasted transaction disappears when its amount can't be read
Status: VERIFIED
Severity: S1
Owner: fixer-imports
Area: Paste a statement
Tester: release review for v1.6 (reproduced at b77e1c5)

## What happens and where
`apps/imports/parsers/pasted.py:59` and `:67`: three purchases, then `2026-12-01 PAYMENT THANK YOU $500.00 CR`: three rows read, `skipped_count` 0, the payment gone. `LOBLAWS 60` as the last line is lost the same way. In the middle the same line is refused, as it should be.

## Expected
A dropped first or last line that starts with a date is said, never swallowed. "CR" after an amount is money in.

## History
- release review: logged
- fixer 9: started
- fixer 9: landed fc072cd. A pasted line that starts with a date and can't be read is named and the paste refused, wherever it is ('We can't read this line: "2026-12-01 LOBLAWS 60". ... Fix the line or take it out, then try again.'; card numbers stripped); the text stays in the box. CR after an amount (next to it or on the next line) is money in, DR or DB money out. Titles, Total, Closing balance, page numbers and other undated lines stay quiet; 'Total' with its amount on the next line used to come in as a transaction and doesn't any more. Tests: test_intake.py, 21 new. 647 passed.
- retest at d0bee25 (orchestrator), in the browser: "LOBLAWS 60" as the last line refuses the paste and quotes the line; "$500.00 CR" reads as $500.00 in. VERIFIED.
