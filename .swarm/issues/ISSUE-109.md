# ISSUE-109: After confirming my email I'm asked to sign in, and only then told I have to wait
Status: VERIFIED
Severity: S2
Area: Sign-up
Tester: 1, cycle 1
Rubric: 2, 3

## Persona and goal
Sam was invited, signs up and follows the email. They want to know whether they're in.

## Steps to reproduce
1. Signed out, /accounts/signup/, sign up as anyone@example.com.
2. Open the link in the email, press "Confirm".

## Expected, and what happened
Expected: "Thanks, your email is confirmed. Your account opens once it's approved; we'll email you", which is what the good /signup/pending/ page says.
Happened: "You have confirmed ..." above an empty Sign In form that starts "If you have not created an account yet, then please sign up first". Sam types their email and password again, and only then learns the account isn't open. The email also says confirming is "to finish setting up your account", and the page before it ("Follow the link provided to finalize the signup process") doesn't mention approval either. Only the small grey line at the bottom of the sign-up form does. Screenshots: t1/shots/j1-confirmed.png, t1/shots/j1-pending.png.

## Suspected files and cause
allauth's default redirect after email confirmation (the adapter's `get_email_verification_redirect_url`): send someone who isn't approved yet to `signup_pending`.

## History
- cycle 1: logged
- fixer 7: in the browser that signed up, confirming already led to the waiting page; opened in any other browser (an email app's, a phone) it went to the sign-in form. Now both land on /signup/pending/. The email and the "Check your email" page say approval comes next. Commit 8fdfdb3
- cycle 1 retest: confirmed in another browser: lands on Waiting for approval; the email and Check your email say so too; signing in or opening /transactions/ before approval gets nowhere (tester 1, 689c8fc)
