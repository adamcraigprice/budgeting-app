# Feature: Plaid Link on phones

## Goal
On a phone, Plaid Link (linking a bank, or reconnecting one) is unusable. Instead of a full-screen
window, a small box appears below the "Open Plaid Link" button, off the bottom of the screen and
behind the bottom bar. The page can't be scrolled to reach it, and it barely responds to taps.
Linking a bank on a phone should work the way it does on desktop: Link covers the screen, scrolls
inside itself, and the page behind it stays still.

### Root cause (reproduced 2026-12-01)
Reproduced in Chromium with Playwright device profiles: iPhone SE, iPhone 13, iPhone 15 Pro Max,
Pixel 7, Galaxy S9+, iPad Mini and iPhone 13 landscape.
- **Every profile is broken:** Link's iframe is `position: static`, 304×154 px, placed just
  below the viewport (for example at y=664 on a 390×664 iPhone 13), and the page behind keeps
  scrolling.
- **Why:** on touch devices, Plaid's `link-initialize.js` positions its iframe by injecting a
  `<style>` element. The rules target `html#plaid-link-temporary-id > body > .plaid-link-iframe`:
  fixed, inset 0, full width and height, top z-index, and `overflow: hidden` on html and body.
  The app's CSP (`style-src 'self'`, from `SECURE_CSP`; the Link pages add only Plaid's script
  and frame) blocks that element. The console shows "Applying inline style violates …
  style-src 'self'", and the iframe is left unstyled at the end of `<body>`.
- **Why desktop works:** on desktop, Plaid sets the iframe's position through its `style`
  property (CSSOM), which the CSP allows, so the bug is phone- and tablet-only.
- **The fix works:** serving the same rules from a same-origin stylesheet, injected into the test
  browser only, made the iframe fixed and exactly viewport-sized on all 7 profiles, with body
  `overflow: hidden`. No CSP change was needed.

## User flow
1. On a phone, open Bank connections, then "Link an institution" (or "Reconnect" on an item).
2. Tap "Open Plaid Link". Link fills the screen above the app's top strip and bottom bar, and the
   page behind can't scroll.
3. Scroll inside Link (the bank list, the account picker), sign in, choose accounts and finish.
   The app saves the item and goes back to Bank connections, as on desktop.
4. Closing Link with its X leaves the page as it was, and the page scrolls again.

## Data changes
None.

## Touches
- **New `static/css/plaid_link.css`:** Plaid's own mobile rules, keyed to
  `html#plaid-link-temporary-id` and `.plaid-link-iframe`, with `!important` as Plaid uses. It is
  loaded only by `templates/plaid_sync/link.html` and `reconnect.html` (a `{% block %}` in
  base.html's head if one doesn't exist yet), and is inert elsewhere: the rules apply only while
  Plaid has set that id on `<html>`.
- **Tests (`apps/plaid_sync/tests/test_link_views.py`):**
  - both pages link the stylesheet and other pages don't;
  - the Link pages' CSP still has no `'unsafe-inline'` and no hashes in `style-src`;
  - the stylesheet holds the selectors Plaid uses, so a rename shows up as a failing check.
- **Browser check script:** a scratch Playwright script (per the browser-check skill) over the 7
  profiles plus desktop, on both pages. It checks that:
  - the iframe's rect equals the viewport and is `position: fixed`;
  - the body doesn't scroll;
  - Link's bank list scrolls inside the iframe;
  - Link's X closes it and restores scrolling;
  - there are no CSP violations other than Plaid's own blocked `<style>`, which is expected and
    harmless once our stylesheet covers it.
- `docs/architecture.md` (Plaid Link section, CSP notes), `docs/decisions.md`.

## Risks and conflicts
- **Plaid can change its markup.** If `link-initialize.js` renames the class or id, the window
  breaks on phones again. Mitigations:
  - the test pins the selectors;
  - the browser check runs whenever the Link pages change;
  - Plaid has kept both names stable across Link v2 releases.
- **Rejected alternatives:**
  - a CSP hash of Plaid's `<style>` (strict, but breaks whenever Plaid edits it);
  - `'unsafe-inline'` styles on the Link pages (loosens the CSP where bank linking happens).
- **Earlier CSP decisions still hold.** "Plaid Link's CSP on its own page only" (2026-10-24) and
  the Permissions-Policy exemption (2026-11-11) stand: the CSP gains nothing, and the policy
  header stays off these pages.
- **OAuth banks on phones** (RBC, TD, Scotiabank and others in Production) open the bank in a new
  tab and need a way back. The app has no `redirect_uri` yet: the "Plaid Link flow" decision says
  desktop uses a popup. Your choice: the fix task tests an OAuth sandbox bank on a phone profile,
  and if the return trip fails, it adds a follow-up task rather than growing this fix.
- **Automated testing has a limit.** In the cloud test environment, automated taps don't get past
  Link's first screen ("Continue without phone number"), on desktop too, so a full sandbox link
  can't be finished there. Your choice: the automated layout checks plus your own sandbox link on
  a real phone after deploy are the sign-off.
- **The cloud environment needed one more host.** `cdn.plaid.com` was added to the environment's
  allowed hosts on 2026-12-01 to reproduce this; Plaid's analytics host stays blocked, which is
  harmless.

## Out of scope
- Plaid's OAuth `redirect_uri` and its return page, unless the fix task finds OAuth broken on
  phones; then it becomes its own task.
- Plaid's hosted Link (a redirect to a Plaid-hosted page) or a native-app SDK.
- Any change to the app's CSP or Permissions-Policy.
- Restyling the Link page itself beyond what the fix needs.
