# UX rubric (the source of truth for every tester and fixer)

Drawn from docs/vision.md, docs/decisions.md and the owner's own feedback. Copia is a private
budgeting app for one person's daily use, and a few invited friends.

## Who it's for
- **The owner**: opens it most days, laptop or phone, for seconds at a time: how am I doing, what
  needs me, find a purchase, get a bank's numbers in when Plaid can't. Technical, but doesn't want
  to think like a developer here.
- **An invited friend or business user**: not technical. Has never heard of a model, a token or
  OFX. Must be able to set up an account, a statement import and the AI without help.

## What it should feel like
Calm, minimal, quick, honest. One accent colour, large key numbers, plain sentences. The assistant
is one press away everywhere, and never in the way.

## The bar
| # | Principle | It's a defect when... |
| --- | --- | --- |
| 1 | **Seconds, not steps.** The common job is one obvious action | a daily task needs more than 3 presses, hunting through menus, or typing what the app already knows |
| 2 | **The next step is obvious.** Every page, empty state, success and error says what to do next, with a button | a dead end, a message with no way forward, two buttons competing, a control whose result is a surprise |
| 3 | **Plain words.** Written for someone who isn't technical | jargon, codes, ISO dates, internal names, blame, or a message that gives the wrong cause |
| 4 | **Numbers are right and explained.** Same figure everywhere, CAD formatted like $1,234.56, transfers never count as spending or income | two pages disagree, a total can't be traced, a wrong sign, a missing thousands comma, a transfer read as pay |
| 5 | **AI-forward, never AI-only.** It answers simple questions simply, proposes, and the user confirms | a simple question fails, an answer is wrong or invented, it asks for what it could look up, something changes without a confirm, or a job can't be done with AI off |
| 6 | **AI sets itself up.** Best model for the key by default, one press to switch, everything else under Advanced | the user has to know a model name, can't find where the key goes, or can't tell what's in use |
| 7 | **Statements just work.** Drop a file, it finds the bank and account, the review is short, undo is complete | asking what the file already says, unexplained duplicates, a review that treats every row the same |
| 8 | **Nothing is lost.** Back, refresh, double click, a second tab, a lost connection, a sign-out | typed text disappears, a double submit makes two rows, back shows stale or broken state |
| 9 | **Feels fast.** Under 1 s for a page, instant feedback for a press, progress for anything longer | a press with no visible reaction in 0.2 s, a wait with no progress, layout jumping |
| 10 | **Phones are first class.** 360 to 430 px wide, thumb-sized targets (44 px), light and dark | sideways scroll, clipped or wrapped amounts, covered buttons, tiny targets |
| 11 | **Looks like one product.** Same spacing, buttons, wording and layout for the same thing | misaligned, doubled, crowded or stray elements; two styles for one job; poor contrast |
| 12 | **Usable by everyone.** Keyboard, screen reader, zoom, reduced motion | focus lost or invisible, unlabelled controls, meaning by colour alone |
| 13 | **Private by design, and it says so.** | an account name or number, key or email reaching the AI; a promise on screen that isn't true |

## Not defects (rules the app keeps on purpose)
The AI never moves money or changes anything alone. No service worker or offline copies. Signing in
again after 30 idle minutes. Sign-ups wait for approval. Deletes are confirmed one by one. A
question containing a name, address or number is blocked. Anything logged in docs/decisions.md: if
a decision itself makes the experience worse, log the ticket as `NEEDS_DECISION`, for the owner.

## Severity
- **S1**: wrong number, lost data, privacy leak, something broken, or a core journey blocked
- **S2**: confusing, slow, clunky, or needs a workaround
- **S3**: polish: wording, spacing, consistency
