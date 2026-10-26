---
name: browser-check
description: Check a UI change in real Chromium (Playwright) against the local dev server - sign in a test user, open the changed pages, and report CSP violations, console errors and page errors. Use in step 4 of /build when a task changes templates, static JS/CSS, CSP or auth pages; not for backend-only changes.
---

Pages or flow to check: $ARGUMENTS (if empty, every page the current task added or changed)

1. Migrate the local DB: `DJANGO_DEBUG=True .venv/bin/python manage.py migrate -v0`.
2. Start the server as a background task, unbuffered, logging to the scratchpad:
   `PYTHONUNBUFFERED=1 DJANGO_DEBUG=True .venv/bin/python manage.py runserver 8000 --noreload > <scratchpad>/server.log 2>&1`
3. Get a signed-in user:
   - Usual case: seed one with `manage.py shell -c` (a `User` plus an allauth `EmailAddress` with
     `verified=True, primary=True`; see the `user` fixture in `apps/users/tests/test_auth.py`) and sign in at `/accounts/login/`.
   - Signup or invite changes: `manage.py create_invite | tail -1 > <scratchpad>/invite.txt` (never
     print the code), sign up, then take the confirm link from the console email in server.log.
   - Admin pages: set `is_staff`/`is_superuser` on the seeded user.
4. Write a Node script in the scratchpad and run it with `NODE_PATH=$(npm root -g) node script.js`.
   Launch with `executablePath` set to the output of `ls /opt/pw-browsers/chromium-*/chrome-linux*/chrome`
   (now `chromium-1243/chrome-linux64/chrome`; the version changes, so look it up, never
   `playwright install`). Before navigating, capture problems:
   - `page.on('console')` (error and warning), `page.on('pageerror')`
   - CSP: `page.exposeFunction('reportCsp', ...)` plus an `addInitScript` that listens for
     `securitypolicyviolation` and reports `violatedDirective` and `blockedURI`
   Visit each page, record status and final path, take screenshots of new pages, print everything at the end.
5. Read the screenshots, then stop the server's background task.
6. Clean up: delete the test users and invites with `manage.py shell -c`.

Checks that prove it worked:
- Every page gives the expected status and lands on the expected path (signed-out pages redirect to `/accounts/login/`).
- Zero CSP violations and zero page errors. Console errors are allowed only for known noise (see gotchas), named in the report.
- Interactive parts (htmx swaps, Alpine components, charts) visibly did their job in the screenshot.

Gotchas:
- Console emails are quoted-printable: strip `=\n` and replace `=3D` with `=` before matching links.
- allauth sends one confirmation email per address every 3 minutes, so use a unique email per run (`browser.check+${Date.now()}@example.com`).
- TOTP codes are single-use: wait for the next 30s window before reusing a secret's code.
- The nav's sign-out form comes first on every page: target `main form button[type=submit]`.
- Don't `pkill -f "manage.py runserver"` in a compound command: it matches and kills your own shell. Stop the background task, or run pkill on its own.
- `runserver --noreload` keeps serving the old version of a template edited after it started:
  stop the background task and start the server again after every template fix, before re-checking.
- Django admin pages have no favicon link, so a `/favicon.ico` 404 there is expected.
- A CSP violation means fixing the template (no inline `<script>` or `style=`), never loosening `SECURE_CSP` without asking.
