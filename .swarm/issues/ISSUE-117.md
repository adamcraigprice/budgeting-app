# ISSUE-117: Resetting a password ends on a page with no way to sign in, and a used link says "Bad Token"
Status: VERIFIED
Severity: S2
Owner: fixer-shell
Area: Password reset
Tester: 1, cycle 1
Rubric: 2, 3, 11

## Persona and goal
Sam forgot their password and wants back in.

## Steps to reproduce
1. Signed out, /accounts/login/, "Forgot your password?", enter an existing user's email, open the link in the email.
2. Choose a new password, press "Change Password".
3. Open the same emailed link again.

## Expected, and what happened
Expected: signed in, or a "Sign in" button; for the used link, "This link was already used. Sign in, or ask for a new one" with both buttons.
Happened:
- The end of the flow is "Password successfully changed." above "Change Password. Your password is now changed." with nothing to press in the card; only the small link in the page's corner.
- The used link is titled "Bad Token": "The password reset link was invalid, possibly because it has already been used."
- "contact us" appears twice with no address (same as ISSUE-110).
- Pressing "Change Password" also throws `form.action.endsWith is not a function` in the console each time (nothing visible breaks).
Screenshots: t1/shots/j6-reset-done.png, t1/shots/j6-reset-sent.png.

## Suspected files and cause
allauth's stock `account/password_reset*.html` templates, not overridden in `templates/account/`. The console error: `static/js/layout.js` line 22 reads `form.action`, which is the button named "action" in allauth's form; `form.getAttribute("action")` is safe.

## History
- cycle 1: logged
- fixer 7: the reset ends on "Your password is changed" with a Sign in button; a used link says "This link no longer works" with Sign in and Send a new link; no "contact us" anywhere; the console error is gone (layout.js). The same stock wording is gone from sign-in, sign-up, change password, sign out, email addresses, "confirm it's you" and two-factor authentication (whose QR code couldn't be scanned in the dark theme). Changing the password now returns to Settings. Commit d45b450
- cycle 1 retest: reset ends on a Sign in button, the used link offers Sign in and Send a new link, no console error (tester 1, 689c8fc)
