# ISSUE-112: The monthly summary says "you kept $-735.18, -111.3% of it" and "Goals: $-607.61 put by"
Status: VERIFIED
Severity: S2
Area: Insights, monthly summary (AI off)
Tester: 1, cycle 1
Rubric: 3, 4

## Persona and goal
The owner reads last month's summary from Home's "Your November 2026 summary is ready".

## Steps to reproduce
1. demo@example.com with AI turned off, after the daily job has written the summaries (I ran `weekly_checkin` and `monthly_summary` from `apps/insights/cron.py` for demo).
2. Home, "Read it" (November 2026), 1280 wide, light.

## Expected, and what happened
Expected: "You spent $735.18 more than came in ($660.74 in, $1,395.92 out)" and "You took $607.61 out of your goals". Money as −$735.18, never $-735.18.
Happened: "Income $660.74: you kept $-735.18, -111.3% of it (-188.1% in October)", the tile "-111.3% kept (-188.1% in October)" and "Goals: $-607.61 put by; sinking funds: $235.00". Nobody keeps minus 111% of their pay. For someone living on savings this is every month of a school term. The line about spending twice the income isn't under "What to watch"; that list holds only "December: $1,479.55 of spending planned". Screenshot: t1/shots/j5-checkin.png.

## Suspected files and cause
`apps/insights/summaries.py` line 346 (income line) and the "put by" line, formatted with `_d()` which puts the sign after the $; the template `templates/insights/` summary page for the tile. No branch for negative savings. The weekly check-in's "put by" line (`apps/insights/checkins.py` line 305) has the same shape.

## History
- cycle 1: logged
- fixer 6: fixed in dc67c92. "You spent $735.18 more than came in" under What to watch, "Took $607.61 out of goals", minus signs before the dollar sign. Summaries already written keep their old text (the tiles change): delete one and let the job write it again to see the new words.
- cycle 1 retest: 'You spent $735.18 more than came in', 'Took $607.61 out of goals'; no negative 'kept' (tester 1, 689c8fc)
