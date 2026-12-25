# ISSUE-124: The weekly check-in says everything two or three times
Status: VERIFIED
Severity: S3
Owner: fixer-money
Area: Insights, weekly check-in (AI off)
Tester: 1, cycle 1
Rubric: 1, 3

## Persona and goal
The owner reads the week's check-in in a few seconds.

## Steps to reproduce
1. demo@example.com, AI off, after the weekly job has run (I ran `weekly_checkin` from `apps/insights/cron.py`). Insights, "Week of 14-20 Dec 2026", 1280 wide.

## Expected, and what happened
Expected: how the week went, and the one or two things worth a look.
Happened: a page 2,800 px tall. The top categories and all six budgets are listed as text, then again as tables; the eight "Worth a look" lines come again word for word as eight coloured cards. The first sentence is good news (spent $158.98 less than usual), then 24 lines of figures.
It also calls four budgets "over" by turning monthly ones into weekly ones: "Entertainment: $42.33 of ≈$6.90, $35.43 over", and further down "$42.33 of $30.00, $12.33 over", for a budget that isn't over at all (ISSUE-111). Screenshot: t1/shots/j5-weekly.png.

## Suspected files and cause
`apps/insights/checkins.py` template text repeats what the check-in page's template renders below it (tables and cards).

## History
- cycle 1: logged
- fixer 6: taken
- fixer 6: fixed in 11b2a76. The text is how the week compares, the budgets over and the two things most worth a look; tables and one short list hold the rest. Monthly budgets count the month so far. An old check-in keeps its long text: delete it and run the job again.
- cycle 1 retest: the text is five lines, each figure once in the tables, 1,792 px tall instead of 2,800, and Entertainment isn't called over. Checked on demo and on a new person (tester 1, 689c8fc)
