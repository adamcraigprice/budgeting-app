# Copia: website blurb

Text for the Projects section of https://adamcraigprice.vercel.app/, matched to the existing
cards (RepRight, Cadence): title, subtitle, a ~30-word description, a plain tech line and one
link. Facts checked against the repo on 2026-12-04 (see the showcase page's sources in
docs/progress.md). Link: https://adamcraigprice.github.io/copia-showcase/ (live once the
`copia-showcase` repository is public and Pages is on).

## Project card (same shape as the others)

**Title:** Copia

**Subtitle:** Privacy-first budgeting app with an AI assistant

**Description (34 words):** A Django budgeting app that pulls bank and investment accounts into
one view through Plaid and statement imports, shows what's safe to spend today, and has an AI
assistant that only proposes changes users confirm.

**Tech:** Django, Python, PostgreSQL, Plaid, htmx, Vercel

**Link:** Showcase — Copia showcase (opens in a new tab) →
https://adamcraigprice.github.io/copia-showcase/

## One line

Copia: a privacy-first budgeting app with read-only bank sync and an AI assistant that only
proposes changes you confirm.

## Short (about 50 words)

Copia is a full-stack budgeting app I built for students whose income swings between co-op and
school terms. It links banks read-only through Plaid, imports CSV and PDF statements, shows
what's safe to spend today, and includes an optional AI assistant that proposes changes the user
previews and confirms before anything is saved.

## Long (about 120 words)

Copia is a full-stack budgeting app I built for students whose income swings between co-op and
school terms. It puts every bank and investment account in one view, through read-only Plaid
links or CSV and PDF statement imports, and shows what's safe to spend today, budgets with
rollover, savings goals and net worth in CAD. An optional AI assistant answers questions and
turns plain-language updates into proposals the user previews and confirms. It runs on Django
6.1 on Vercel's serverless free tier with Neon Postgres and no background workers: long jobs
resume within a 300-second budget. Bank data is encrypted at rest, every query is scoped to its
user, and a redaction scanner and leak tests keep account numbers out of every AI prompt.
3,923 tests.
