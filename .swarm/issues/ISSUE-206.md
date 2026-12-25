# ISSUE-206: "Refresh to see them" on the import review throws away what I just picked and ticks rows I unticked
Status: VERIFIED
Severity: S2
Owner: fixer-imports
Area: Import review, AI suggestions
Tester: 2, cycle 1
Rubric: 8, 7, 5

## Persona and goal
The owner starts fixing rows straight away, while the page says "Asking the AI to suggest categories for 6 rows...".

## Steps to reproduce
1. demo@example.com, AI on, 1280 wide, light. Import a file with merchants the app doesn't know (t2/files/bmo-overlap.csv into BMO Student Chequing).
2. At once: give the first row a category (Gifts & donations) and untick the second.
3. Wait for "The AI suggested something for 1 row. Refresh to see it" and press it.

## Expected, and what happened
Expected: my picks and ticks stay; suggestions only fill rows I haven't touched. Better still, they appear without a refresh.
Happened every time, with two different files: the row I set to Gifts & donations has the AI's pick (Dining once, Shopping once), and the row I unticked is ticked again, so it would be imported. No warning. A plain browser refresh does the same. The app itself asks for the press that loses the work, and the longer the AI takes, the more there is to lose. Screenshots: t2/shots/ref_1.png, t2/shots/ref_2.png.

## Suspected files and cause
`templates/ai/partials/suggestion_notice.html` line 7 links to the group's page, and the review keeps picks only in the browser until Import. Swap in just the suggested rows with htmx (skipping changed ones), or have the link carry the form's current state.

## History
- cycle 1: logged
- fixer 5: taken
- fixer 5: facc29c. No refresh: when the AI answers, its categories (marked AI) and tidier names appear in the rows, except where you picked a category; ticks are left alone. Checked with a made-up AI answer, not a paid one. A browser refresh still starts the review over.
- tester 2, cycle 2: VERIFIED at f796469. With a made-up AI answer (no live call): I picked Gifts & donations on one row and unticked another while it was thinking. Both stayed, the other rows got the suggestion marked AI, and Import took exactly my two ticked rows with those categories.
