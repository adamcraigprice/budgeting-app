# ISSUE-107: Adding a savings goal on Dec 24 drops "safe to spend today" to $0.00, while the goal says it needs nothing yet
Status: VERIFIED
Severity: S2
Area: Goals, Home, Budgets (safe to spend)
Owner: fixer-money
Tester: 1, cycle 1
Rubric: 4, 3, 2

## Persona and goal
Sam sets a first goal ("New oven", $3,000 by June 30, $600 saved) near the end of a month, then checks what they can spend today.

## Steps to reproduce
1. sam.shop@example.com, today Dec 24. Income $2,100 every 2 weeks. Budgets: Groceries $400 a month ($323.73 spent), Dining $60 a week ($11.99 spent). Safe to spend today: $21.53 (checked by hand: 76.27 / 8 + 48.01 / 4).
2. Plan, Goals & funds, "Add a goal": New oven, 3000, 2027-06-30, already saved 600. Save.
3. Read the goal page, then Home.

## Expected, and what happened
Expected: a goal that starts today asks for a share of this month (or starts next month), and the pages agree. The plan has $3,191.43 left over this month, so a person would say the oven doesn't touch the food money.
Happened: the goal page says "On track: an even path from 24 Dec 2026 needs $0.00 by today" and, next to it, "Still needed this month $342.86". Home says "Safe to spend today $0.00, your budgets leave $21.53 a day, but funds and goals need more", right under the headline "$183.47 is left in this month's budgets". A full month's saving is asked from the last 8 days ($42.86 a day), out of the grocery and dining budgets only, and pay arriving tomorrow isn't considered. The number the app is built around reads $0.00 the moment someone does the right thing. Screenshots: t1/shots/j4-goal-saved.png, t1/shots/j4-home-fold.png.

## Suspected files and cause
As decided (docs/decisions.md, 2026-10-26 "Sinking funds" and "Goal planning": the current period counts in full, and the need comes off safe to spend). Options for the owner: prorate the first month from the goal's start date; or take goals off what the plan leaves over first, and off the budgets only when that runs out.

## History
- cycle 1: logged
- owner's answer, Dec 25: yes. The first month asks for a share, from the day the goal starts, and the later months make up the rest
- fixer 6: 1f9f8ca: a goal or fund that starts after the 1st asks its first month for days left (start day included) over the days in the month; later months make up the rest, the last taking the rounding (New oven 2,400: 98.97 for December, then 383.51 a month). Goal page, goals list, plan, Budgets, Home, the behind card, the AI's preview and figures use the same number. Money added on the first day counts against the share. A start on the 1st or in an earlier month is unchanged: 37,118 made-up goals compared with the old code, none a cent off.
- retest at 1f9f8ca (orchestrator), $2,400 to save from Dec 25 to Jun 30: $87.05 for December, then $385.50 a month (checked by hand); safe to spend goes from $20.00 to $7.56, the same on Home and Budgets. VERIFIED.
