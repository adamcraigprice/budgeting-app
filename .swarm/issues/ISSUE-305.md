# ISSUE-305: The amounts in an account's Returns table are cut off on a phone
Status: VERIFIED
Severity: S2
Owner: fixer-imports
Area: Account page, Returns
Tester: 3, cycle 1
Rubric: 10, 4

## Persona and goal
The owner checks how much they put into their TFSA.

## Steps to reproduce
demo@example.com, light, 360 x 844 and 390 x 844.
1. Accounts, Wealthsimple TFSA, scroll to Returns.

## Expected, and what happened
Expected: label and amount both readable, like the other tables, which turn into lists on phones.
Happened: at 360 the amounts read "$2,4" and "$2,0", and Withdrawals, Dividends and Fees show no amount at all. At 390 they read "$2,449." and "$0.0". The box scrolls sideways, but nothing hints at it. Fine at 430. Screenshots: t3/shots/ret-360.png, ret-390.png.

## Suspected files and cause
`templates/banking/partials/account_returns.html` line 14: a label and amount table that needs 363 px in a 309 px box and isn't turned into a list on phones. Let the label wrap.

## History
- cycle 1: logged
- fixer 5: taken
- fixer 5: ad785dc. The labels wrap; at 360 px every amount shows in full and nothing scrolls sideways.

## Retest notes
- tester 3, retest on 09f0f74: 360 and 390 px: labels wrap, all five amounts whole, nothing scrolls sideways. t3/shots/rvm.png.
