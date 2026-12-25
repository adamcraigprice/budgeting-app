# ISSUE-216: Trends is a wall of zeros for someone with no transactions
Status: VERIFIED
Severity: S3
Owner: fixer-money
Area: Trends, empty state
Tester: 2, cycle 1
Rubric: 2, 3

## Persona and goal
A new person looks around before importing anything.

## Steps to reproduce
1. empty@example.com, 1280 wide, light, /trends/.

## Expected, and what happened
Expected: as on the other empty pages: one line on what Trends shows and an "Import a statement" button.
Happened, twice: "At this pace you'll spend $0.00 by 31 December" over a flat red chart with a scale of $0.10 steps, six boxes of "No spending in...", one of them unfinished ("No spending in the 12 weeks to ."), then "No-spend days: 24 of 24" and "Longest run without eating out: 24 days", which reads as praise for having no data. No button anywhere on the page. All 33 other pages checked say what they're for, and nearly all have the button. Screenshot: t2/shots/e_trends_.png.

## Suspected files and cause
`templates/insights/trends.html`: one empty state for a user with no transactions at all. Line 108 uses `weeks.spans.last.label`, which is empty for this person.

## History
- cycle 1: logged
- fixer 6: fixed in a845f84. One line on what Trends shows and Import a statement; the last week is named again.
- tester 2, cycle 2: VERIFIED at f796469. One line on what Trends shows and an Import a statement button; nothing else on the page.
