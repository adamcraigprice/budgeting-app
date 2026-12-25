# ISSUE-913: Columns learned from one bank's paste are used for another's, with the signs swapped
Status: VERIFIED
Severity: S2
Owner: fixer-imports
Area: Paste a statement
Tester: release review for v1.6 (reproduced at b77e1c5)

## What happens and where
`apps/imports/parsers/mapped.py:127`: a card page (purchases positive) mapped first, then a chequing page with `RENT -$780.00` and `PAYROLL $1500.00`: rent comes in as +780, payroll as -1500, and "Does this read right?" isn't shown.

## Expected
For pasted text the saved mapping fills in the answers, and the examples and the swap button are always shown. Files keep the logged behaviour (2026-10-23).

## History
- release review: logged
- fixer 9: started
- fixer 9: landed e917e51. The box now says its rows were pasted: the saved mapping fills in the answers (the one that counts money out like this page, when there are several), and 'Does this read right?', the examples and 'In and out are swapped' always show. A swap saves a second set of answers instead of changing the first, the same answers aren't saved twice, and answers for pasted rows never overwrite a mapping files are read with. Files: unchanged. Also in 912's spirit: a table copied with its tabs reads CR/DR and names a dated line it can't read. Tests: test_intake.py, 5 new; tried in the browser with your two pages. 652 passed.
- retest at d0bee25 (orchestrator): pasted rows always show "Does this read right?" with the swap button; the mapping-reuse case is covered by its test and read in the code. VERIFIED.
