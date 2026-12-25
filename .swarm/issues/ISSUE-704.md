# ISSUE-704: When my accounts add up to less than nothing, Net worth shows "$-50.00"
Status: VERIFIED
Severity: S3
Owner: fixer-last
Area: Net worth
Tester: fixer-small noticed it while on ISSUE-214; logged by the orchestrator
Rubric: 4, amounts formatted like $1,234.56

## Steps to reproduce
A user whose only account that counts as an asset is an overdrawn chequing account (-$50.00). Open Net worth.

## Expected, and what happened
Expected: "−$50.00", as everywhere else. Happened: "$-50.00" under Assets.

## Suspected files and cause
Templates that write a dollar sign before the `money` filter where the figure can be negative; `signed_money` puts the minus first. Check every such total, not only this one.

## History
- fixer-last: each amount in Home's net worth note, and Trends' bold total, has nowrap; measured in one piece with no sideways scroll at 320, 390 and 412 (a11e710)
- fixer-last: 704 and 602 fixed together: every figure that can fall below zero is signed (Net worth, Home, Budgets, safe to spend, Trends, Runway, check-ins, summaries); an overpaid card adds in "By type" and Runway; the minus stays on the amount's line in the tiles (90a49a1)
- logged by the orchestrator from fixer-small's report

## Retest notes
- tester 3, retest on ff2598a: the format and the sums are right: chequing at −$50.00 with a card overpaid by $50, then by $20, at 390 and 1280. No '$-' or double minus on Home, Net worth, Budgets, Accounts, Runway or Trends, and net worth agrees ($0.00, then −$30.00). What's left, S3: on Home the net worth tile's small line breaks between the minus and the amount at 320, 390 and 412, so it reads '−$50.00 in assets, −' and then '$20.00 owed'. templates/insights/dashboard.html line 63: each amount needs the nowrap the big figures have. The bold total on Trends does the same at 320 only. Runway's reason is wrong for this user: logged as 707.
- retest at 3e9484b (orchestrator): "−$50.00 in assets" stays in one piece at 390. VERIFIED.
