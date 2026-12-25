# ISSUE-119: A new person's first button is "Plaid setup guide", and the easy way in isn't mentioned
Status: VERIFIED
Severity: S2
Owner: fixer-shell
Area: Home, Getting started
Tester: 1, cycle 1
Rubric: 2, 3, 1

## Persona and goal
Sam, not technical, signs in for the first time and wants to see their money.

## Steps to reproduce
1. Sign in as a new user (or empty@example.com), 1280 wide, light, then 390 wide.
2. Read Home from the top. Then import a first statement and look at Home again.

## Expected, and what happened
Expected: one clear first step, the one that takes a minute: "Drop a statement from your bank". It creates the account, the transactions and the balance in one go. Plaid as the advanced alternative.
Happened: "You've spent $0.00 so far this month." over a list of seven equal grey buttons. The first is "Add your accounts: Link a bank with your own Plaid keys", button "Plaid setup guide" (a developer sign-up), then "Add an account by hand" (nine fields). Step 2 says "Linked banks sync on their own. For the rest, import CSV or PDF statements", in file-type words, without saying it also does step 1, or that you can drop a file right there. Nothing is highlighted, so nothing says where to start. "Pay as dated periods, so a co-op term, a school term or a salary all fit" is written for a student.
After the first import the list still fills the whole first screen (1,000 px on a laptop, more on a phone), so the numbers Sam just brought in are below the fold: Home doesn't look alive until four steps are done or the list is hidden. Screenshots: t1/shots/j1-home-fold.png, t1/shots/ph-empty-home.png, t1/shots/j2-home2.png.

## Suspected files and cause
`templates/users/partials/checklist.html` (order, wording, every step the same weight, finished and optional steps keep their full height) and its place above the key numbers in `templates/insights/dashboard.html`; `apps/insights/home.py` headline for a user with no transactions.

## History
- cycle 1: logged
- fixer 7: taken
- fixer 7: the checklist shows one step with one filled button (first "Bring in a statement from your bank", then income, then a budget), the rest folded under "All 7 steps, in any order"; Plaid is the second choice for accounts; a Home with nothing in it says "Welcome. Let's bring in your money."; the key numbers are on the first screen at 1280 and just under the card at 390. Commit d168d10
- cycle 1 retest: one step with one filled button (Choose a statement), the rest folded, Plaid no longer first; after the first import the key numbers are on the first screen at 1280 and start on it at 390 (tester 1, 689c8fc)
