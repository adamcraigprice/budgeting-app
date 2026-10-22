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
- A few invited friends, each with separate encrypted data and their own Plaid and AI keys.
  I never pay for anyone else's Plaid or AI usage.

## Core features
<!-- The handful of things it has to do. Bullets. -->
- One place for every account: link through Plaid (read-only) or add manually and import CSV/PDF
  statements. Both feed the same accounts and transactions.
- Net worth (total, by account, by type) and over time, in CAD, with USD accounts (mainly
  investments) converted at the Bank of Canada rate. TFSA/FHSA/RRSP contribution room warnings.
- Statement import parsed on the server only, with merchant cleanup, categorization, duplicate
  detection, a review screen and undo.
- Daily, weekly and monthly category budgets with progress bars, "safe to spend today", sinking
  funds, rollover, recurring expense detection and a subscription audit.
- Income and expenses modelled as dated periods, so co-op, school terms and full-time work all fit.
  Optional term mode, net pay estimates (federal + Ontario), runway, goals and scenarios.
- Insights and graphs: trends, comparisons, top merchants, heatmap, streaks, month-end projection.
- An optional, off-by-default AI assistant on the user's own free key (Groq by default). It answers
  questions and proposes changes that apply only after the user previews and confirms them.
  It never sees banking identifiers or statements.
- Security first: per-user data scoping, field encryption, 2FA, an audit log, and one-click
  export and delete.

## Out of scope
<!-- Things it deliberately won't do, at least for now. Keeps scope creep out. -->
- Moving money: no payments, transfers or any Plaid product that can move funds.
- Personalized investment advice or "buy this stock" picks (education only, with a disclaimer).
- Sending statement files, statement headers or banking identifiers to any LLM.
- Paid hosting, always-on background workers, or paying for anyone else's AI or Plaid usage.
- LLM providers or tiers whose terms allow training on prompts.
- Public signups (invite-only), and commercial use (Vercel Hobby is for personal use).
- Native mobile apps, investment returns tracking, shared budgets and tax filing in v1
  (see "Later ideas" in the roadmap).

## Done for v1 means
<!-- How you'll know the first version is finished. A short checklist. -->
- [ ] Deployed free on Vercel + Neon, with `check --deploy` passing and the daily cron secured
- [ ] All my accounts (Plaid-linked or imported) show up, with net worth in CAD
- [ ] BMO, CIBC and Wealthsimple CSV and PDF statements import with review and undo
- [ ] Daily/weekly/monthly budgets and "safe to spend today" work with AI off
- [ ] With AI on, chat answers questions and proposes changes I confirm, and the leak tests prove no
      sensitive pattern reaches any prompt
- [ ] Friends can be invited, connect their own Plaid and AI keys, and export or delete their data
