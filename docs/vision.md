# Vision

<!-- What this app is and why it exists. Changes rarely. Edit sections in place. -->

## One-liner
<!-- One sentence a friend would understand. -->
A private budgeting web app that puts all my bank and investment accounts in one view, helps me
spend on purpose day to day, and has an optional AI assistant that suggests changes I approve.

## Problem
<!-- What's annoying or missing today, and for whom. -->
- About $25-30k sits across TFSA, FHSA, RRSP, chequing and investment accounts (some in USD) at
  BMO, CIBC and Wealthsimple, with no single view of the total or where it's going.
- I've been overspending: a $6k Spain/Portugal trip and eating out almost every day.
- Income swings a lot: high co-op income while living at home, then terms where I pay rent.
  Most budgeting tools assume one steady salary, or just say "stop spending".
- I want budgets that allow spending, show what's safe to spend today, and adapt when life
  changes, with an assistant I can tell about changes in plain language.

## Who it's for
<!-- The actual users. Often just "me" or "me and a few friends". -->
- Me: a 4th-year UW CS student graduating April 2028. The app must keep working when I'm working
  full-time, so nothing assumes I'm a student.
- A few invited friends, each with their own Plaid and AI keys and their own data, scoped to them
  and encrypted at rest. I never pay for anyone else's Plaid or AI usage. One server key encrypts
  everyone's data, so as the operator I could technically read it, their keys included. A privacy
  note tells them so.

## Core features
<!-- The handful of things it has to do. Bullets. -->
- One place for every account: link through Plaid (read-only, on each user's own Plaid keys, kept
  in sync daily and on demand, with a reconnect prompt when a link breaks) or add accounts manually
  and import statements. Both feed the same accounts and transactions.
- Net worth (total, by account, by type) and over time, in CAD, with USD accounts (mainly
  investments) converted at the Bank of Canada rate. TFSA/FHSA/RRSP contribution room warnings.
- Bulk CSV and PDF statement import (several files and banks at once), parsed on the server only by
  per-bank parsers, with a column-mapping screen for unknown layouts, merchant cleanup,
  categorization that learns from corrections, duplicate detection, a review screen and undo.
  Transfers between a user's own accounts don't count as spending.
- Daily, weekly and monthly category budgets (default and custom categories) with progress bars,
  "safe to spend today", sinking funds, rollover, recurring expense detection and a subscription
  audit.
- Income and expenses modelled as dated periods, so co-op, school terms and full-time work all fit.
  Optional term mode, net pay estimates (federal + Ontario), runway, goals and scenarios.
- Insights and graphs: category breakdown, trends, week and month comparisons, income vs expenses
  and savings rate, top merchants, heatmap, streaks, month-end projection. Proactive insight cards,
  weekly check-ins and monthly summaries, written by the AI when it's on and from templates when
  it's off.
- An optional, off-by-default AI assistant on the user's own key (Groq's free tier by default). It
  answers questions, explains investing basics (education only, no picks), suggests categories the
  rules couldn't, and turns plain-language updates into proposed changes. Nothing it suggests
  applies until the user previews and confirms it. Every call goes through one gateway, it never
  sees banking identifiers or statements, and what was sent is logged for the user to check.
- Security first: sign-ups approved by hand (or by invite), per-user data scoping, field encryption,
  2FA (it always guards the admin panel), an audit log,
  and one-click export and delete.

## Out of scope
<!-- Things it deliberately won't do, at least for now. Keeps scope creep out. -->
- Moving money or pulling identifiers from Plaid: no payments or transfers, and no Plaid products
  beyond Transactions, Balance and Investments (Auth and Identity return full account numbers and
  personal details).
- Personalized investment advice or "buy this stock" picks (education only, with a disclaimer).
- Sending statement files, statement headers or banking identifiers to any LLM.
- Paid hosting, always-on background workers, or paying for anyone else's AI or Plaid usage.
- LLM providers or tiers whose terms allow training on prompts.
- Unreviewed public signups (anyone can sign up, but each account waits for my approval), and
  commercial use (Vercel Hobby is for personal use).
- In v1: native mobile apps, tax filing, and everything under "Later ideas" in the roadmap
  (including a mobile PWA, shared budgets, a tax season helper and investment returns tracking)
  until it's promoted with /add-feature.

## Done for v1 means
<!-- How you'll know the first version is finished. A short checklist. -->
- [ ] Deployed free on Vercel + Neon, with `check --deploy` passing and the daily cron secured
- [ ] All my accounts (Plaid-linked or imported) show up, with net worth in CAD
- [ ] BMO, CIBC and Wealthsimple CSV and PDF statements import with review and undo
- [ ] Daily/weekly/monthly budgets and "safe to spend today" work with AI off
- [ ] With AI on, chat answers questions and proposes changes I confirm, and the leak tests prove no
      sensitive pattern reaches any prompt
- [ ] Friends can be invited, read a privacy note on what I can technically access, connect their
      own Plaid and AI keys, and export or delete their data
