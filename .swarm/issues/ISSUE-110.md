# ISSUE-110: The confirmation email's pages leave you stuck: "contact us" with no contact, and a used link that reads as broken
Status: VERIFIED
Severity: S2
Area: Sign-up, email confirmation pages
Tester: 1, cycle 1
Rubric: 2, 3, 11

## Persona and goal
Sam signed up; the email is late, or they press the link in it a second time (common on a phone).

## Steps to reproduce
1. Sign up at /accounts/signup/. Read the page you land on (/accounts/confirm-email/).
2. Open the emailed link, press "Confirm", then open the same link again.

## Expected, and what happened
Expected: a "Send it again" button; and for a used link, "Your email is already confirmed" with what happens next.
Happened:
- The first page says "Please contact us if you do not receive the verification email within a few minutes": no address, no button to send it again (signing in does, but nothing says so), no way to fix a mistyped address.
- The used link says "This email confirmation link expired or is invalid. Please issue a new email confirmation request." It gives the wrong cause (it worked), in jargon, with no button.
- The confirm page reads "Please confirm that sam.shop@example.com is an email address for user sam.shop@example.com."
These pages also use other words and capitals than the rest ("Verify Your Email Address", "Sign Up", next to "Waiting for approval"). Screenshots: t1/shots/j1-after.png, t1/shots/j1-confirm.png.

## Suspected files and cause
allauth's stock templates `account/verification_sent.html` and `account/email_confirm.html`, not overridden in `templates/account/`.

## History
- cycle 1: logged
- fixer 7: own pages for "Check your email" (names the address, Send it again button, Sign up again for a mistyped address) and the confirm link (used, expired and cut-short each say so, with what to do). Sending again within 3 minutes says to wait; an address that already has an account gets identical pages. Commit 8fdfdb3. Capitals and wording on the sign-in, sign-up and other account pages follow with ISSUE-117
- cycle 1 retest: Check your email has Send it again, a used link says it's already confirmed (with Sign in once approved), an existing address gets the same page word for word. Sending again after 3 minutes was tried on bf2a00c only: same words for new, existing and pending addresses. The time the answer takes still differs: ISSUE-501 (tester 1, 689c8fc)
