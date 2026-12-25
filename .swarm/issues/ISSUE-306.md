# ISSUE-306: With the phone's text set larger, Home breaks names into single letters and slides sideways
Status: VERIFIED
Severity: S2
Owner: fixer-phone
Area: Home, bottom bar
Tester: 3, cycle 1
Rubric: 12, 10

## Persona and goal
Someone who needs bigger text opens Home.

## Steps to reproduce
demo@example.com, 390 x 844, light, with the root font size at 150%, 175% and 200% (what a larger text setting does).
1. Open / and scroll to Latest transactions.
2. Look at the number tiles and at the bottom bar.

## Expected, and what happened
Expected: at 200% rows stack, words stay whole, and nothing needs sideways scrolling.
Happened: at 150% the page is 445 px wide and "Farmers market" reads "Farm / ers / mark / et"; at 175% and 200% it is one letter per line. At 200% the page is 594 px wide, tile amounts run out of their tiles, and the bar on the other pages reads "Ass...", "Sp...", "Acc...". Fine at 130%. Page zoom to 200% on a laptop also works well. Screenshots: t3/shots/m23.png, m20.png, m19.png.

## Suspected files and cause
The three-column rows on Home keep date and amount at full width and leave the name what's left, with `overflow-wrap: anywhere`. `.stats` stays at two columns. Sizes in rem grow but the 699px breakpoint doesn't: `minmax(min(100%, 9rem), 1fr)` tiles and a wrapping row would follow the text.

## History
- cycle 1: logged
- cycle 1: fixed in 9b6557e. At 150, 175 and 200% Home is 390 px wide, tiles go one by one, rows stack (date over, amount under when it has no room), words stay whole, the bottom bar's five names are whole at 13 px. Transactions rows stack too at 200%. All 38 pages checked at 200% on 390 px: none slides sideways.

## Retest notes
- tester 3, retest on 09f0f74: 150 and 200% at 390 px: Home and Transactions are 390 px wide, names whole, rows stack, the five names in the bar whole. Small leftover, not reopened: at 200% a two-digit count on Assistant covers part of the Spending icon. t3/shots/rvm.png.
