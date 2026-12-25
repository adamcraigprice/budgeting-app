# ISSUE-106: I added my rent and phone bill, and the Bills page says I have none
Status: VERIFIED
Severity: S2
Area: Plan, Bills
Tester: 1, cycle 1
Rubric: 2, 4

## Persona and goal
Sam wants one page with their bills: rent, phone.

## Steps to reproduce
1. As sam.shop@example.com, 1280 wide, light: Home, "Coming up", press "Bills".
2. Press "Add a recurring expense": "Rent", $780, monthly, first payment Jan 1 2027 (the next one due). Do the same for "Phone plan", $45, from Jan 3.
3. Go back to Bills.

## Expected, and what happened
Expected: both bills are listed with their next date, like the owner's are under "Other recurring expenses".
Happened (rent, then again with the phone plan): saving lands on another page ("Income and recurring expenses"), and Bills still shows only "0 totaling $0.00/mo" and "No subscriptions yet". Nothing says two bills start next week, though Home's Coming up lists Rent on Jan 1 and its "Bills" link opens this page. The form asks for "The first payment date", so typing the next due date is the natural answer, and it hides the bill until that day. Screenshot: t1/shots/j4-bills-after-rent.png.

## Suspected files and cause
`apps/planning/recurring.py` `audit()`: `if ... or not expense.is_active_on(today): continue` drops expenses that haven't started yet. Keep the ones that start later ("starts Jan 1"), and skip only ended ones. With no subscriptions but other bills, the "Subscriptions 0 totaling $0.00/mo" tile is also the wrong headline for a page called Bills.

## History
- cycle 1: logged
- fixer 6: fixed in d994f7d. Bills lists every regular bill with its next date and the monthly total, the ones that start later too, and adding, editing or deleting one from there comes back to it.
- cycle 1 retest: rent from Jan 1 and phone from Jan 3 are on Bills right away (next payment, 2 totaling $825.00/mo, 'Starts then'), and saving comes back to Bills (tester 1, 689c8fc)
