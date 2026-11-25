# Feature: Approved sign-up and admin-only 2FA

## Goal
Anyone can create an account from the sign-up page without an invite link, but the account can't
be used until an admin approves it from an email. Separately, admins (staff or superuser) sign in
with just their password like everyone else, and the two-factor code is asked only when they open
the admin panel (`/admin/`), which needs 2FA set up to enter at all.

## User flow
Sign-up and approval:
1. A visitor opens `/accounts/signup/` (linked from the sign-in page), reads the privacy note link,
   and signs up with email and password.
2. They get the usual confirmation email. Until they confirm, nothing else happens.
3. When they confirm, they land on a "Waiting for approval" page instead of the app. Signing in
   before approval shows the same page (no app pages, no data).
4. Every active superuser gets an email "New sign-up waiting for approval" with the new email
   address, the sign-up time and one button, "Review sign-up".
5. The button opens `/signup/review/<signed token>/` (no sign-in needed): the email, sign-up time
   and two buttons, Approve and Decline. Only pressing a button (POST) changes anything, so a mail
   client's link preview can't approve. The link expires after 7 days and stops working once
   anyone has decided (it then says who already did, approved or declined).
6. Approve: the account becomes active, the person gets "Your account is ready" with a sign-in
   link, and an audit event is written. Decline: the account and its email address are deleted
   (no data exists yet), the person gets a short "Your sign-up wasn't approved" email, and the
   same `AccountDeletion`-style trace is left (no email kept).
7. Invite links keep working and skip steps 3-6: an invite counts as approval in advance.
8. The daily cron deletes accounts still pending (unconfirmed or undecided) 14 days after sign-up.

Admin-only 2FA:
1. A staff or superuser account signs in with email and password only, even with TOTP set up, and
   uses the app like any user. Non-staff accounts with 2FA on are still asked at sign-in.
2. Opening any `/admin/` page checks: staff and active (as now), then 2FA. Without an
   authenticator, it redirects to the two-factor setup page with "Set up two-factor
   authentication to use the admin". With one, and no code entered yet this session, it redirects
   to allauth's code page (`mfa_reauthenticate`) and back to the admin page afterwards.
3. Once the code is entered, the admin works for the rest of the session (sessions end after 30
   idle minutes, as now). Signing in again asks again on the next admin visit.
4. Recovery codes, turning 2FA off or on, and changing the email or password also need a code
   this session for anyone with 2FA on (`users/mfa.py`): allauth alone would accept a password
   re-entry there, which a stolen password passes (found in the release review).

## Data changes
- `users.User`: new `approval` field, choices `approved | pending` (default `approved`, so
  existing users, `createsuperuser` and invite signups need nothing), plus `approval_decided_at`
  and `approval_decided_by` (FK to User, null, set null). Pending users are saved with
  `is_active=False`; approving sets `is_active=True`. Declined users are deleted, so there's no
  `declined` value. One migration with the defaults; no data migration (every existing row is
  approved and active).
- No new tables. Approval links are Django `signing` tokens (salted, `TimestampSigner`, 7-day
  max age) over the user's id and their `approval` value, so a decided link can't be replayed and
  no token is stored.
- Admin 2FA uses allauth's authentication records in the session (a `mfa` record with
  `reauthenticated`), nothing stored.

## Touches
- `apps/users/models.py`, a migration: the approval fields.
- `apps/users/adapters.py`: `is_open_for_signup` always open; `save_user` saves invite signups as
  approved (as now, redeeming the invite) and the rest as pending and inactive; `get_login_stages`
  swaps allauth's `AuthenticateStage` for a subclass that skips staff; inactive-pending accounts
  go to the waiting page (allauth's `account_inactive` template overridden or a respond hook).
- `apps/users/services.py`: `approve_signup`, `decline_signup` (atomic; a decline leaves only the anonymous AccountDeletion trace and a log
  line, since an audit row would name the person; conditional
  update so two admins clicking at once can't both decide), `notify_admins_of_signup`,
  `purge_stale_pending`.
- `apps/users/signals.py` or the adapter: on allauth's `email_confirmed`, email the superusers.
- `apps/users/views.py`, `config/urls.py`: the review page (`@login_not_required`, rate limited
  through `core.ratelimit`, `no-store`) and the waiting page.
- `apps/users/admin.py`: the admin gate (an `AdminSite` subclass or a wrapper around
  `admin_view`/`has_permission`) after `secure_admin_login`; `UserAdmin` shows `approval` and can
  filter by it.
- `core.views.cron_daily`: one more step for `purge_stale_pending`.
- `templates/account/email/` (or `templates/users/email/`): admin notice, approved and declined
  emails, branded like the others (HTML + text). `templates/users/signup_review.html`,
  `templates/account/account_inactive.html`, the sign-in page's sign-up link,
  `templates/account/signup.html` copy.
- `templates/users/partials/privacy_note.html`: "invite-only" becomes "sign-ups are approved by
  the person who runs this app"; the admin bullet says admins see pending sign-ups.
- `config/settings/base.py`: `ACCOUNT_RATE_LIMITS` entry for the review page; signup rate stays.
- Tests: `apps/users/tests/test_signup_approval.py`, `test_admin_mfa.py`, updates to
  `test_invites.py` (signup no longer closed without an invite) and `test_auth.py`.
- Docs: architecture.md (Auth, Friend onboarding, data model, Daily cron), vision.md (the
  invite-only lines), decisions.md.

## Risks and conflicts
- **Contradicts logged decisions** (you approved the change in this plan, 2026-11-25): "Auth:
  allauth, TOTP, axes, invite-only" and "Auth details" (signup open only with an invite), the
  vision's "Public signups (invite-only)" out-of-scope line and "invite-only signup" in Security
  first. Logged as a superseding decision.
- **Admin password alone now opens your financial data.** With 2FA skipped at sign-in for staff,
  a leaked admin password reaches that account's own data (not the admin). Your choice; lockouts
  (axes) and rate limits still apply.
- **Approval by link alone:** anyone with access to an admin's inbox can approve sign-ups. The
  link is signed, single-use, expires in 7 days, and approving needs a button press. An approved
  stranger still sees only their own data (every query is scoped to request.user).
- **Sign-up spam:** open sign-up sends a confirmation email per sign-up and an admin email per
  confirmed sign-up, against Brevo's 300 a day. allauth's signup rate limit (per IP) stays, admin
  emails go only after the address is confirmed, and stale pending accounts are purged.
- **Account enumeration:** keep allauth's `ACCOUNT_PREVENT_ENUMERATION` default, and the waiting
  page must not reveal whether an address was approved, declined or never existed.
- **Inactive users and axes/allauth:** `ModelBackend` refuses inactive users, so a pending user
  signing in sees the waiting page via allauth's inactive flow. Needs a test that a pending user
  can't reach any app page or API and that the cron/Plaid/AI paths skip them (they own no data).
- **No superuser:** if no active superuser exists, nobody is notified. The cron logs a warning
  once a day when pending accounts exist and no superuser has an email.
- **allauth internals:** the stage subclass and the session's authentication records are allauth
  65.20.1 behaviour; pin-covered by tests so an upgrade that changes them fails loudly.
- **Vercel Hobby** is for personal, non-commercial use; open sign-up doesn't change that, but the
  app stays for friends, not the public.

## Out of scope
- Approving from inside the admin panel (the email link is the way; the User admin just shows the
  status).
- Choosing which admins get the email (every active superuser does).
- Making 2FA mandatory for non-staff users, or removing it for them.
- Passkeys / WebAuthn, trusted-browser "remember this device" for the admin.
- CAPTCHA or email-domain allowlists for sign-up.
- An in-app invite page for every user (still an open product decision).
