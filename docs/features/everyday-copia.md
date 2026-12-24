# Feature: Everyday Copia

## Goal
Copia does a lot; this milestone makes the everyday parts quick. You open it most days, on a
phone or a laptop, to see how you're doing, find a purchase, or get a bank's numbers in when
Plaid can't. Each of those should take seconds, and the assistant should be one press away
wherever a question comes up. The app keeps its rules: the AI only proposes, statements are read
in memory, and everything works with AI off.

## Pain points it answers
Found by using the app as you would, on demo data, on a laptop and at phone width.

| When you... | What got in the way | What happens now |
| --- | --- | --- |
| have a bank Plaid can't read | You had to know the account, the layout and the dates, and pick them per file | Drop the file on any page; it finds the bank and account, and Import says which dates to download |
| import a statement | Net worth stayed where Plaid left it | The closing balance is saved with the import, and undone with it |
| review 80 imported rows | Every row weighed the same | The few worth a look come first; the rest fold into a line |
| use a bank we have no layout for | A column-mapping form | A guess with your own rows shown: "Does this read right?" |
| open Home | Numbers with no story | One sentence on how you're doing, what needs you, what's coming up, the latest purchases |
| wonder "why?" | Open the assistant, type it out | A button beside the number asks it |
| pay cash | A form | "I paid $14.50 cash for lunch" becomes a proposal |
| look for a purchase | Six filter fields | One box: "coffee over $5 last month" |
| use a phone | Tables ran off the screen, amounts broke across lines | Rows become lists with each value named |
| come back after 30 minutes | A sign-in page squeezed into part of the page | The page reloads into sign-in, then back |

## User flow
1. **Catch up a bank.** Import lists each account that depends on statements, how far it's known,
   the dates to download ("Oct 16 to Dec 23") and how to do it at that bank. Drop the files, there
   or on any page. Each shows what it is, its dates and totals, and the account it goes into with
   the reason. Review, import, and see what changed.
2. **Start the day on Home.** Read the sentence, clear "Needs you", ask a question in the box.
3. **Go anywhere, find anything.** Ctrl K (Cmd K, "/" or the search button): a page, a
   purchase, or a question for the assistant.
4. **On a phone.** Add to Home Screen installs Copia; a long press on its icon offers Ask,
   Import and Add.

## Data changes
`ImportBatch`: `bank_name`, `closing_balance`, `closing_date`, `balance_snapshot`, `last4`,
`covers_to`. `ColumnMapping`: `balance_column`. `Parser.OFX`. Migrations imports 0009 to 0011.

## Touches
`apps/imports/` (intake, balances, coverage, recap, parsers/ofx, parsers/details), `apps/insights/`
(today, home, the dashboard), `apps/ai/` (toolsets, kinds/transactions, templatetags/ask),
`apps/transactions/` (search, the list), `apps/core/` (navigation commands, middleware, manifest),
`static/js/` (imports, palette, drop, chat, layout), `static/css/app.css`, `templates/`.

## Risks and conflicts
- Refines decisions: the "not updating" banner on every page (2026-12-02), what Home shows and in
  what order, and panel starters that only fill the box (2026-11-17). Each is logged on 2026-12-24.
- Files from your real banks haven't been tried: the layouts come from the OFX standard and the
  banks' help pages.
- An account number in an OFX file is cut to its last 4 digits as it's read; the bank's own
  transaction IDs are never kept. Unknown layouts are guessed by rules and confirmed on screen,
  never sent to an LLM. An account's name reaches a proposal's card, never the model.

## Out of scope
New banks' own PDF layouts; a service worker or offline pages (`no-store` holds for the installed
app too); sharing a file to the app from a phone's share sheet (it would need a POST without our
CSRF token); a longer session or passkeys (asked in the roadmap).
