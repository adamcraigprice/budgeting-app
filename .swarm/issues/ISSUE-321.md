# ISSUE-321: A date typed wrong by decades is saved without a word
Status: VERIFIED
Severity: S2
Owner: fixer-money
Area: Add a transaction, add an account
Tester: 3, cycle 1
Rubric: 4, 8

## Persona and goal
The owner mistypes the year.

## Steps to reproduce
demo@example.com, 390 or 1280 wide.
1. /transactions/new/ with the date 2062-12-20, Save.
2. /banking/accounts/new/ with an opening balance dated 2030-01-01, Save.
3. /budgets/new/ with a start date of 2090-01-01, Save.

## Expected, and what happened
Expected: "That's 36 years from now. Is the year right?", or a refusal of dates far ahead.
Happened: all three saved with no question. The transaction then sits on top of the list as the newest one, and belongs to no month anybody looks at.

## Suspected files and cause
No upper limit on `date` in the transaction, balance and budget forms. About a year ahead leaves room for post-dated entries.

## History
- cycle 1: logged

## Also seen
- tester 2, cycle 1 (1280, light): a date typed 2036-01-01 is accepted too, and Home lists it first under Latest transactions as "Jan 1", with no year. A smaller case: a purchase dated Dec 31, entered on Dec 24, already counts in "Spent this month" and in its budget, while the projection's "so far" leaves it out.
- fixer 6: fixed in f2c7752. Transaction, balance, holdings and budget dates over a year ahead or 50 years back are refused ("That's 36 years from now. Check the year."); a balance can't be dated after today. Post-dated entries within a year still count in this month's spending, as before.

## Retest notes
- tester 3, retest on 09f0f74: 2062-12-20 on a transaction, 2030-01-01 on an opening balance, 2090-01-01 on a budget: all refused next to the field, 'That's 36 years from now. Check the year.'
