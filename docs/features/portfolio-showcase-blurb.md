# Copia: website blurb

Text for the Projects section of https://adamcraigprice.vercel.app/, matched to the existing
cards (RepRight, Cadence): title, subtitle, a ~30-word description, a plain tech line and one
link. Facts checked against the repo on 2026-12-04 (see the showcase page's sources in
docs/progress.md). Link: https://adamcraigprice.github.io/copia-showcase/ (live once the
`copia-showcase` repository is public and Pages is on).

## Project card (same shape as the others)

**Title:** Copia

**Subtitle:** Budgeting app for uneven co-op income

**Description (33 words):** Pulls my bank and investment accounts into one place through Plaid
and statement imports, tells me what I can spend today, and has an AI assistant that suggests
changes but can't make them without me.

**Tech:** Django, Python, PostgreSQL, Plaid, htmx, Vercel

**Link:** Showcase — Copia showcase (opens in a new tab) →
https://adamcraigprice.github.io/copia-showcase/

## One line

Copia: a budgeting app I built for my own co-op income, with read-only bank sync and an AI
assistant that suggests changes I approve.

## Short (about 50 words)

My income swings between co-op terms and school terms, and the budgeting apps I tried all
assumed a steady paycheque, so I built Copia. It links my banks read-only through Plaid, imports
CSV and PDF statements, tells me what I can spend today, and has an optional AI assistant whose
changes only apply after I confirm them.

## Long (about 120 words)

My income swings between co-op terms and school terms, and the budgeting apps I tried all
assumed a steady paycheque, so I built Copia for myself and a few friends. It pulls every bank
and investment account into one place through read-only Plaid links or CSV and PDF statement
imports, and shows what I can spend today, budgets with rollover, savings goals and net worth in
CAD. An optional AI assistant answers questions and turns messages like "I got a co-op job" into
changes I preview and confirm. It's Django 6.1 on Vercel's free tier with Neon Postgres and no
background workers, so long jobs have to resume within a 300-second limit. Bank data is
encrypted at rest, and leak tests keep account numbers out of every AI prompt. 3,923 tests so
far.
