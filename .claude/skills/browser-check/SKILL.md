---
name: browser-check
description: Check a UI change in real Chromium (Playwright) against the local dev server - sign in a test user, open the changed pages, and report CSP violations, console errors and page errors. Covers error pages (404, 403, 400, CSRF, 429, 500) through a scratch settings module. Use in step 4 of /build when a task changes templates, static JS/CSS, CSP, auth pages or error pages; not for backend-only changes.
---

Pages or flow to check: $ARGUMENTS (if empty, every page the current task added or changed)

1. Migrate the local DB: `DJANGO_DEBUG=True .venv/bin/python manage.py migrate -v0`.
2. Start the server as a background task, unbuffered, logging to the scratchpad:
   `PYTHONUNBUFFERED=1 DJANGO_DEBUG=True .venv/bin/python manage.py runserver 8000 --noreload > <scratchpad>/server.log 2>&1`
3. Get a signed-in user:
   - Usual case: seed one with `manage.py shell -c` (a `User` plus an allauth `EmailAddress` with
     `verified=True, primary=True`; see the `user` fixture in `apps/users/tests/test_auth.py`) and sign in at `/accounts/login/`.
   - Invite changes: `manage.py create_invite | tail -1 > <scratchpad>/invite.txt` (never
     print the code), open it, sign up, then take the confirm link from the console email in
     server.log. An invite sign-up is approved, so confirming signs it in.
   - Sign-up without an invite: sign up and confirm the same way; the account is pending and
     lands on `/signup/pending/`. To approve it, seed a reviewer (an active staff superuser with
     an email) before confirming, take the `/signup/review/<token>/` link from the "New sign-up
     waiting for approval" console email and press Approve (or Decline) on that page.
   - Admin pages: set `is_staff=True, is_superuser=True` and give the user a TOTP authenticator
     (`TOTP.activate(user, "JBSWY3DPEHPK3PXP")` from `allauth.mfa.totp.internal.auth`). Staff sign
     in with the password alone; the first admin page then redirects to
     `/accounts/2fa/reauthenticate/?next=...`: post a current code there (compute it in the script,
     or in Python with `format_hotp_value(hotp_value(secret, int(time.time()) // 30))`, as
     `apps/users/tests/test_admin_mfa.py` does). Without an authenticator every admin page
     redirects to `/accounts/2fa/`. The same code page guards recovery codes, 2FA on/off, email
     and password pages for anyone with 2FA on (`apps/users/mfa.py`).
4. Write a Node script in the scratchpad and run it with `NODE_PATH=$(npm root -g) node script.js`.
   Launch with `executablePath` set to the output of `ls /opt/pw-browsers/chromium-*/chrome-linux*/chrome`
   (now `chromium-1243/chrome-linux64/chrome`; the version changes, so look it up, never
   `playwright install`). Before navigating, capture problems:
   - `page.on('console')` (error and warning), `page.on('pageerror')`
   - CSP: `page.exposeFunction('reportCsp', ...)` plus an `addInitScript` that listens for
     `securitypolicyviolation` and reports `violatedDirective` and `blockedURI`
   Visit each page, record status and final path, take screenshots of new pages, print everything at the end.
5. Read the screenshots, then stop the server's background task.
   - **Error pages** (a task touched `templates/4xx.html`, `500.html`, `403_csrf.html`, the
     handlers in `config/urls.py` or `core/ratelimit.py`): with DEBUG on Django shows its own
     debug pages, so run the server on scratch settings instead. In `<scratchpad>/bc/` write
     `bc_settings.py` (`from config.settings.local import *`, then `DEBUG = False`,
     `WHITENOISE_USE_FINDERS = True`, `WHITENOISE_AUTOREFRESH = True`, `ROOT_URLCONF = "bc_urls"`)
     and `bc_urls.py` (import `handler500` and `urlpatterns` from `config.urls`; add
     `login_not_required` routes under `/bc/` that raise `RuntimeError`, `PermissionDenied` and
     `SuspiciousOperation`, and that call `django.views.csrf.csrf_failure` and
     `core.ratelimit.too_many`; then `*urlpatterns`). Start it with
     `PYTHONPATH=<scratchpad>/bc DJANGO_SETTINGS_MODULE=bc_settings` and no `DJANGO_DEBUG`. Visit
     `/no-such-page/` and each `/bc/` route signed out and signed in, and print each response's
     status, `cache-control` and whether `content-security-policy` is set. Put "secret" in the
     raised messages and check no page shows it. Never add these routes to the repo.
6. Clean up: delete the test users (pending ones too) and invites with `manage.py shell -c`.

Checks that prove it worked:
- Every page gives the expected status and lands on the expected path (signed-out pages redirect to `/accounts/login/`).
- Error pages: the right status, our layout (the 500 stands alone), `Cache-Control: no-store`, a CSP header, and no exception text.
- Zero CSP violations and zero page errors. Console errors are allowed only for known noise (see gotchas), named in the report.
- Interactive parts (htmx swaps, Alpine components, charts) visibly did their job in the screenshot.

Gotchas:
- Console emails are quoted-printable: strip `=\n` and replace `=3D` with `=` before matching links.
- allauth sends one confirmation email per address every 3 minutes, so use a unique email per run (`browser.check+${Date.now()}@example.com`).
- TOTP codes are single-use: wait for the next 30s window before reusing a secret's code.
- The account menu's sign-out form (in the sidebar) comes first on every page: target
  `main form button[type=submit]`.
- Don't `pkill -f "manage.py runserver"` in a compound command: it matches and kills your own shell. Stop the background task, or run pkill on its own.
- `runserver --noreload` keeps serving the old version of a template edited after it started:
  stop the background task and start the server again after every template fix, before re-checking.
- On error pages the browser logs the page's own status ("Failed to load resource: 404") as a
  console error: that is the page under test, not a problem. Anything else still counts.
- Without `WHITENOISE_USE_FINDERS` a DEBUG-off dev server serves no CSS (there is no
  collectstatic output), so every error page looks unstyled and the check proves nothing.
- Django admin pages have no favicon link, so a `/favicon.ico` 404 there is expected.
- A CSP violation means fixing the template (no inline `<script>` or `style=`), never loosening `SECURE_CSP` without asking.
