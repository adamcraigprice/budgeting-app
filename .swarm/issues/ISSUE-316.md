# ISSUE-316: My net worth is cut off on a tablet and beside the assistant
Status: VERIFIED
Severity: S2
Owner: fixer-phone
Area: Home, number tiles
Tester: 3, cycle 1
Rubric: 4, 10

## Persona and goal
The owner opens Home on a tablet. Their net worth has five digits.

## Steps to reproduce
demo@example.com, light. On BMO Student Chequing save a balance of 17071.99, so net worth is $22,019.16.
1. Open / at 768 and at 1024 wide.
2. At 1366 wide, open the assistant beside Home.

## Expected, and what happened
Expected: the whole amount inside its tile.
Happened: "$22,019.16" runs 10 px past the tile at 768 and 7 px at 1024, and the last digit is cut by the screen edge. At 1366 with the assistant open it runs 21 px over and the month-end projection 3 px. Six digits would lose more. Fine at 360, 390, 900 and 1100. Screenshots: t3/shots/big-768.png, big-1024.png.

## Suspected files and cause
`.stats` in `static/css/app.css` line 806: four columns with a fixed large figure. Size the figure to its tile (container query units or `clamp`), or drop to two columns by the width of the container.

## History
- cycle 1: logged
- cycle 1: fixed in 9b6557e. A tile's figure is sized from its tile (container query): $1,000,623.57 fits at 360, 390, 768, 1024 and 1280. Home's four tiles stand two by two where four don't fit (768, 1024, beside the assistant).

## Retest notes
- tester 3, retest on 09f0f74: $176,024.16 fits its tile at 360, 768, 1024 and at 1366 beside the assistant. t3/shots/rvn.png.
