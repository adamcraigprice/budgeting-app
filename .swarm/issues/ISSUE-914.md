# ISSUE-914: Amounts without a sign all go one way, even when the running balance says otherwise
Status: VERIFIED
Severity: S2
Owner: fixer-imports
Area: Paste a statement, CSV mapping
Tester: release review for v1.6 (reproduced at b77e1c5)

## What happens and where
`apps/imports/parsers/mapped.py:293`: TIM $5 / $95, PAYROLL $60 / $100, METRO $6 / $40: payroll is guessed as -60 though the balance rose by 60.

## Expected
The sign comes from the change in the balance when there is one and it adds up.

## History
- release review: logged
- fixer 9: started
- fixer 9: landed 820570c. For pasted text, when the running balance adds up from row to row (newest or oldest first), each amount goes the way the balance went: TIM -5, PAYROLL +60, METRO -6, with 'The running balance adds up on every row' and the closing balance offered. An opening balance row with only a balance settles the oldest row; without one the oldest amount is taken as money out, and the last pasted row is always one of the examples. Two readings that both fit, or a balance that doesn't add up: guessed as before, shown. A card's page that prints what you owe after each row reads the wrong way round at first (what you owe rising looks like money in); the swap button fixes it and is remembered. Files: unchanged, with a test. Also: a copied row with a blank balance no longer passes for CIBC's file with no header. Tests: test_intake.py, 14 new. 666 passed.
- retest at d0bee25 (orchestrator), in the browser: payroll beside a rising balance reads as $60.00 in, the three purchases as out. VERIFIED.
