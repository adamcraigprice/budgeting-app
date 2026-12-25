# ISSUE-317: The review's tick boxes and category pickers have no name for a screen reader
Status: VERIFIED
Severity: S2
Owner: fixer-imports
Area: Import review
Tester: 3, cycle 1
Rubric: 12, 7

## Persona and goal
Someone who uses VoiceOver reviews an import.

## Steps to reproduce
demo@example.com, any width. Upload a CSV, open the review, read the accessibility tree.

## Expected, and what happened
Expected: "Import Lazeez Shawarma, $17.44, Dec 23" and "Category for Lazeez Shawarma", as the Transactions list already does.
Happened: every row is `checkbox ""` and `combobox ""`, so nobody can tell what is being unticked. The tick box is also 18 px and not inside a label, which makes it hard to hit with a thumb. The 18 other pages I checked had no unnamed controls.

## Suspected files and cause
The review's row template in `templates/imports/`: no `aria-label` on the two inputs. Wrapping the tick box in a label that fills its cell fixes the size too.

## History
- cycle 1: logged
- fixer 5: taken
- fixer 5: 096c119. Tick boxes read 'Import North Bakery, -$11.07, Dec 2' and lists 'Category for North Bakery'; the tick box sits in a 44 px label, on activity rows too.

## Retest notes
- tester 3, retest on 09f0f74: 36 controls in view, none unnamed; a press 12 px beside the tick box still unticks it. t3/shots/r34c.png.
