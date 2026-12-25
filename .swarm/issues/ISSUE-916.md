# ISSUE-916: Transactions gets slow with thousands of rows of the same few amounts
Status: VERIFIED
Severity: S3
Owner: fixer-imports
Area: Transactions
Tester: release review for v1.6 (reproduced at b77e1c5)

## What happens and where
`apps/transactions/transfers.py:133`: `_score` runs its regexes before it looks at the date gap. 5,000 rows in five amounts: 1.3 s on every load; 4,700 realistic rows 0.14 to 0.28 s.

## Expected
Account and date gap first.

## History
- release review: logged
- fixer 9: started
- fixer 9: landed c61923a. Accounts and dates come first, and rows are looked up by date instead of comparing every two with one amount. On the same machine: 5,000 rows in five amounts, matching 2.14 s to 0.06 s (the whole possible() 2.56 s to 0.47 s, the rest is loading the rows); 4,700 realistic rows, matching 0.023 s to 0.006 s (0.34 s to 0.33 s in all, nearly all loading). Same pairs and same unclear ones: checked on both sets and by a test against the old way on 12 random sets. Tests: test_transfers.py, 3 new. 1,146 passed.
- checked at d0bee25 (orchestrator): read in the code and covered by its test. VERIFIED.
