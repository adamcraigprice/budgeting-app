# ISSUE-302: Pressing Save twice on a slow connection adds the thing twice
Status: VERIFIED
Severity: S1
Owner: fixer-shell
Area: Every add form: transaction, goal, trip
Tester: 3, cycle 1
Rubric: 8, 9, 4

## Persona and goal
The owner adds a coffee on a slow connection. Nothing seems to happen, so they press Save again.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light. The request reaches the server at once, the answer takes 3 s (script: t3/j6f.js).
1. /transactions/new/: pick an account, "Twice tapped", 4.75, press Save.
2. Press Save again 0.9 s later.
3. The same on /planning/goals/new/ and /planning/trips/new/.

## Expected, and what happened
Expected: one press counts, and the button shows it's working.
Happened: two transactions, two goals and two trips ("Added Twice tapped." shown twice), so spending is overstated. Save looks the same 50, 200 and 1,000 ms after the press, which is what invites the second one. Already safe: Import on the review (3 rows once), Confirm on an AI proposal (added once), and a budget (one per category).

## Suspected files and cause
`static/js/layout.js` lines 20-36 disable the button only when the form's action ends with /accounts/login/. Widening that to every POST form (busy state, re-enabled on `pageshow` so Back works) covers the double tap. A one-time form token on the server would also cover a resend by reloading.

## History
- cycle 1: logged

## Also seen
- tester 2, cycle 1 (1280, light, 400 ms network delay, script t2/dbl2.js, three runs): two clicks 250 ms apart make two transactions, two goals and two incomes. Pressing Enter twice in the Add a transaction form does the same, so disabling the button alone may not be enough: check the second submit too. An instant double click with no delay makes only one, on all 11 add forms I tried.
- fixer 7: every POST form goes out once per press (static/js/forms.js: ring on the button, second press or Enter ignored). A resend by reload or without JavaScript goes where the first one went with "That was sent twice, so it was only done once." (SentTwiceMiddleware); an answer with an error or a sign-in question doesn't count as done. Commit 48f508d.

## Retest notes
- tester 3, retest on 09f0f74: transaction, goal, trip, account, fund, each with 4 presses during a 2.5 s answer: one saved, ring on the button. Answer lost, then reload: one saved, 'That was sent twice'. Two real identical purchases (fresh form, Back and Save again, two tabs): both saved every time.
