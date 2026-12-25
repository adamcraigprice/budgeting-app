# ISSUE-318: In the dark theme the spending calendar says the opposite of what it shows
Status: VERIFIED
Severity: S2
Owner: fixer-phone
Area: Trends, spending calendar
Tester: 3, cycle 1
Rubric: 4, 11, 12

## Persona and goal
The owner looks for their most expensive day.

## Steps to reproduce
demo@example.com, 390 x 844, dark.
1. /trends/, scroll to the calendar and read the line below it.

## Expected, and what happened
Expected: the words match the picture in both themes.
Happened: "The darker a day, the more you spent", but in the dark theme the biggest day (Dec 1, $835.52) is the lightest square, so the quiet days read as the expensive ones. Screenshots: t3/shots/c390d-trends.png, S_c390d-05.png.

## Suspected files and cause
`static/css/app.css` lines 53-56: heat-3 and heat-4 get lighter in dark, which is a sound choice. The caption in `templates/insights/trends.html` line 226 is fixed. "The stronger the colour" fits both, or add a small less-to-more key.

## History
- cycle 1: logged
- 2026-12-25 fixer-phone: the caption says 'The stronger the colour, the more you spent' and 'a dashed outline means no spending' (7e306e5). Read at 390 dark and 360 light.

## Retest notes
- tester 3, retest on 09f0f74: dark at 390: 'The stronger the colour, the more you spent', and Dec 1 is the strongest. t3/shots/rvm.png.
