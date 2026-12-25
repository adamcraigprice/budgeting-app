# ISSUE-320: After I choose a file on a phone, what happened to it is off the screen
Status: VERIFIED
Severity: S2
Owner: fixer-imports
Area: Import, choosing a file
Tester: 3, cycle 1
Rubric: 2, 7, 10

## Persona and goal
The owner picks a statement from the phone's files.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light.
1. /imports/new/, Choose files, pick a CSV. Don't scroll.
2. The same with an empty file.

## Expected, and what happened
Expected: the file's card, its message and the Review button come into view.
Happened: the screen hardly changes. The card starts at 704 px and Review is at 1,008 px, while the bottom bar starts at 787 px. With a bad file the reason starts at 760 px or lower, so it looks as if nothing was picked. Screenshots: t3/shots/j3b-0.png, j5-empty_csv.png.

## Suspected files and cause
Nothing scrolls to the result after the upload. `scrollIntoView({ block: "nearest" })` on the new card, and less text above it on phones.

## History
- cycle 1: logged
- fixer 5: taken
- fixer 5: 00bbe0b. Once a file is read (or refused) its card and the Review button scroll into view, above the tab bar; nothing moves when they already are.

## Retest notes
- tester 3, retest on 09f0f74: 390 px: after choosing, the card is at 395 to 624 px and Review at 648 px, above the bottom bar (787). The empty file and the photo are seen with 326.
