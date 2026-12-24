# ISSUE-210: Rows copied from my bank's web page aren't understood, and what I pasted is gone when I try again
Status: OPEN
Severity: S2
Owner: fixer-imports
Area: Import, Paste rows
Tester: 2, cycle 1
Rubric: 7, 8, 3

## Persona and goal
The owner copies three lines from the bank's website instead of downloading a file. That's what "Paste rows" is for.

## Steps to reproduce
1. demo@example.com, 1280 wide, light, /imports/new/, Paste rows.
2. Paste one cell per line, as many bank pages copy: `Dec 23, 2026` / `LCBO WATERLOO` / `$22.40` / `Dec 24, 2026` / `INDIGO` / `$34.99`, each on its own line. Press "Read these rows".
3. Again with columns separated by spaces: `2026-12-23   LCBO WATERLOO   22.40`. After the error, press "Paste rows" again.

## Expected, and what happened
Expected: two transactions, or a plain message about what to paste, with my text still in the box.
Happened, twice each:
- Step 2 splits on the comma inside the date and shows "New layout · 0 transactions", with a form asking which column is which: column 1 "Dec 23 · LCBO WATERLOO · $22.40", column 2 "2026". No answer to that form can work.
- Step 3 is refused, and the box is empty when opened again, so the text has to be copied from the bank again.
Pasting from a spreadsheet (tabs) works very well. Screenshots: t2/shots/re_paste.png, t2/shots/paste_junk2.png.

## Suspected files and cause
The pasted text goes through the CSV reader as "Pasted rows.txt" (`static/js/imports.js`, then the generic layout in `apps/imports/parsers/`). Before offering the column form, it could try "date line, text line, amount line" and "two or more spaces", and skip the form when no column can be a date. The textarea is cleared on submit whatever the answer.

## History
- cycle 1: logged
