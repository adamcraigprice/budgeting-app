# ISSUE-915: "You have $-1,200.00 in cash"
Status: VERIFIED
Severity: S3
Owner: fixer-imports
Area: Can I afford it
Tester: release review for v1.6 (reproduced at b77e1c5)

## What happens and where
`apps/insights/afford.py:117`.

## Expected
`signed_money`, like everywhere else.

## History
- release review: logged
- fixer 9: started
- fixer 9: landed 33b800d. Every amount in afford.py is written with signed_money: 'You have −$1,200.00 in cash after what you owe on credit cards'. Test: test_afford.py, 1 new. 392 passed.
- checked at d0bee25 (orchestrator): read in the code and covered by its test. VERIFIED.
