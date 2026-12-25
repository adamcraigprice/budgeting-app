# ISSUE-121: "Came in $600.00, income, not transfers" for a row called "Wealthsimple Cash Transfer"
Status: VERIFIED
Severity: S2
Owner: fixer-imports
Area: Statement import, categories
Tester: 1, cycle 1
Rubric: 4, 7

## Persona and goal
Sam imports only their BMO statement and reads the recap.

## Steps to reproduce
1. New user, drop `t1/samples/bmo-chequing-2026-12.csv`, review, "Import 4 rows" (tried twice, before and after an undo).

## Expected, and what happened
Expected: a row whose own text says transfer, from another of Sam's banks, starts as Transfer, or at least isn't announced as income.
Happened: "[DS]WEALTHSIMPLE CASH TRANSFER, $600.00" is left uncategorized with no hint, and the recap says "Came in $600.00, income, not transfers". It counts as December income until the Wealthsimple statement is imported too (then it's linked correctly by itself, which works very well). Someone who doesn't import the other bank keeps $600 of income they never earned. Screenshot: t1/shots/j2-recap.png.

## Suspected files and cause
The built-in rules file card-payment wording under Transfer (docs/issues.md ISSUE-14) but not "<bank> transfer" on a chequing account; the recap counts uncategorized money in as income. The recap could word it "$600.00 came in, not sorted yet".

## History
- cycle 1: logged
- fixer 5: taken
- fixer 5: fc3bd7c. 'Wealthsimple Cash Transfer' and other transfers in a bank's own words now suggest Transfer (your own rules still win; fees, e-transfers with a person and bare bank names don't). The summary says 'not sorted yet' for money in with no category, instead of 'income, not transfers'.
- cycle 1 retest: WEALTHSIMPLE CASH TRANSFER starts as Transfer; the summary says Came in $0.00, and 'not sorted yet' for money in with no category (tester 1, 689c8fc)
