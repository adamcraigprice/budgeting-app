# ISSUE-116: Home never says that half of my spending has no category
Status: VERIFIED
Severity: S2
Area: Home, Needs you
Tester: 1, cycle 1
Rubric: 1, 2, 5

## Persona and goal
Sam after the first import, and the owner on an ordinary week: "what do I need to do here?"

## Steps to reproduce
1. sam.shop@example.com after importing the three sample files, AI off: 3 rows uncategorized, $829.44 of $1,484.81. Open Home.
2. demo@example.com, AI off or on without having asked for suggestions: 12 uncategorized transactions. Open Home.

## Expected, and what happened
Expected: "3 transactions need a category" with a "Sort them" button under Needs you, as the import recap words it.
Happened: nothing. Sam's Home has no Needs you section at all, and "Uncategorized 55.9%" is the biggest slice of the chart at the very bottom, as plain text without a link. The owner's 12 rows aren't mentioned. Only AI category suggestions are ever listed, so with AI off the job is invisible. You have to know to open Spending and press the "Uncategorized" chip (that page then works well). Screenshots: t1/shots/j2-home2.png, t1/shots/j5-home-fold.png.

## Suspected files and cause
`apps/insights/home.py` `needs()` has lines for imports, transfers, AI suggestions, check-ins, room and subscriptions, but none for uncategorized rows. The Uncategorized row of the category table in `templates/insights/dashboard.html` could link to /transactions/?q=uncategorized.

## History
- cycle 1: logged
- fixer 6: fixed in 8eb47c3. "12 transactions need a category", with "Sort them" to that list, AI on or off.
- cycle 1 retest: Home: '12 transactions need a category', Sort them, with AI off; '2' for a new person (tester 1, 689c8fc)
