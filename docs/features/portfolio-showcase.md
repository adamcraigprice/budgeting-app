# Feature: Portfolio showcase

## Goal
A public page you can send to employers that explains what Copia does and how it was built, with
screenshots, short user-story videos and the engineering choices behind it (privacy, security,
AI that only proposes, Decimal money math, serverless with no workers). Plus a short blurb and a
link for the Projects section of your website (https://adamcraigprice.vercel.app/).

The app's code stays private. The showcase lives in a separate public repository with a README
and a GitHub Pages site, so a link never leads to a 404 and nothing from this repo (history,
docs, keys) is exposed. Every screenshot and video uses a made-up demo account, never your real
data.

## User flow
For you, while building it:
1. `/build` adds a dev-only `seed_demo` command that creates a demo user ("Alex", a co-op
   student) with fake accounts, imported statements, budgets, sinking funds, goals, income periods,
   holdings and a few months of history, run through the app's own services.
2. A capture script signs in as the demo user on the local dev server (Playwright, real
   Chromium), takes the screenshots and records the user-story videos, and converts them to small
   MP4 files (ffmpeg) with a poster image each.
3. For the AI clips, the script uses the DEBUG dev keys from `seed_dev_credentials` (Groq, with
   Cloudflare as fallback) on the fake data. You don't sign in for anything; if a clip needs your
   own account after all, I'll tell you which page to open and what to record.
4. I write the showcase page and README in a new repository, which I create as private (this
   session can only create private repos). You make it public and turn on Pages, then check the
   page.
5. I give you a short and a long blurb with the Pages link for your website's Projects section,
   in the format your site's project cards already use.

For an employer opening the page:
1. A hero section: name, a one-line pitch, a looping clip of the dashboard, links to the video
   stories and to your site, and a note that the code is private and available on request.
2. User stories, each a short captioned video with 2-3 sentences:
   - "Start of term": import CSV and PDF statements from several banks at once, review the
     cleaned merchants, categories and duplicates, confirm, undo.
   - "Can I spend this?": the dashboard, safe to spend today, budgets with rollover, sinking
     funds and a goal.
   - "Got a co-op job": tell the AI assistant in plain language; it proposes the income period
     and budget changes, you preview and confirm; the change log shows what it did.
   - "Where's my money?": net worth across accounts in CAD with USD converted, investments and
     contribution room, the Trends charts.
   - "Linking a bank": Plaid Link in Sandbox, read-only, with the reconnect banner.
3. A feature grid with screenshots (light and dark theme where it helps).
4. "How it's built": stack, a simple architecture diagram (request, cron, webhook; no workers),
   and the security and privacy choices (per-user scoping, field encryption, admin-only 2FA,
   approved sign-ups, no banking identifiers ever sent to the AI, the redaction scanner and leak
   tests, bring-your-own keys, no-training providers).
5. Numbers that are true on the day it's written (tests, apps, milestones), taken from the repo,
   not estimated.

## Data changes
None in the app's models. A new dev-only management command creates demo rows in the local
database; it refuses to run unless DEBUG is on.

## Touches
- New: `apps/core/management/commands/seed_demo.py` (or under the app it fits best), its tests.
- New: `scripts/showcase/` (capture and recording script, ffmpeg conversion), output written
  outside the repo or gitignored.
- New public repository `adamcraigprice/copia-showcase` (Pages at
  https://adamcraigprice.github.io/copia-showcase/): `README.md`, `index.html`, `style.css`,
  `media/shots/` (the screenshots used, as 1600px WebP: `<name>-light.webp`, plus
  `<name>-dark.webp` where a dark capture exists) and `media/videos/` (the five story MP4s, the
  dashboard loop and their JPEG posters, copied as recorded). About 9 MB in all.
- docs: this spec, roadmap, decisions, progress, architecture (Project tooling: the demo
  command and capture script).

## Risks and conflicts
- **Privacy:** no real data, emails, keys, institution numbers or Plaid IDs in any capture. The
  demo user's email is `demo@example.com`; screenshots are checked by hand and by a script that
  greps the page text for the dev keys before saving. Fits "Never store full account numbers",
  "Never send banking identifiers to the LLM" (only fake data reaches Groq) and "No global keys
  in production code" (the dev keys are only used in DEBUG, as `seed_dev_credentials` already
  does).
- **Private code:** the page must describe the app accurately without linking to it. Claims are
  checked against docs/architecture.md and decisions.md. If you make the main repo public later,
  its full history needs a secrets check first.
- **Name:** the app's header says "Budget", while emails and the Vercel URL use "Copia". The page
  says Copia. Screenshots will show "Budget" in the sidebar unless the header is renamed first
  (optional task 6, ask first).
- **Video size:** GitHub refuses files over 100 MB and Pages sites over 1 GB. Each clip aims
  for under 60 seconds and about 5 MB (H.264 MP4, 1280 wide, no audio), with captions burned in
  or shown on the page.
- **Live AI clips** depend on Groq's free-tier limits and the gateway's pacing; the script
  waits rather than retrying fast, and a clip can be re-recorded.
- **Vercel Hobby is personal, non-commercial:** a portfolio page is fine; the page doesn't
  invite sign-ups to the live app.

## Out of scope
- Making this repo public or adding a public README to it.
- A marketing site, custom domain or analytics on the page.
- Sign-ups to the live app from the page (no "try it" link; your call later).
- Narrated audio or professionally edited video.
- Changes to the app's features beyond the optional header rename.
