# ISSUE-303: With a keyboard, one press of the down arrow saves a wrong category
Status: VERIFIED
Severity: S2
Owner: fixer-shell
Area: Transactions list, category picker on a row
Tester: 3, cycle 1
Rubric: 12, 8, 1

## Persona and goal
Someone who uses the keyboard, on Windows or Linux, wants to move a row from Shopping to Transit.

## Steps to reproduce
demo@example.com, 1280 wide, light, Chromium on Linux.
1. Open /transactions/ and Tab to a row's category picker (Shopping).
2. Press the down arrow once, meaning to walk down the list.
3. Press it again. Reload.

## Expected, and what happened
Expected: arrows move through the choices, and the choice is saved on Enter or on leaving the picker. Focus stays on the picker.
Happened, twice: the first press already saved the next category in the list (Shopping became Subscriptions; the second time Subscriptions became Transfer, which takes the row out of spending). The row is then replaced, focus falls back to the top of the page, and the second press does nothing. A category more than one step away can't be reached with arrows alone, and going on means tabbing through the page again.

## Suspected files and cause
`transaction_row.html` saves on `change`, which these browsers fire for each arrow press on a closed picker, and `hx-swap="outerHTML"` on the row throws the focused element away. Give the select a stable id (htmx puts focus back on the same id) and save on blur or Enter when the change came from the keyboard.

## History
- cycle 1: logged

## Also seen
- tester 2, cycle 1 (1280, light, twice): typing to jump does it too. On Spotify, "Gr" (for Groceries) saved "Gifts & donations" at the G. The down arrow on Netflix (Subscriptions) saved Transfer.
- fixer 7: arrows and letters only move through the choices; Enter or leaving the picker saves, Esc puts it back, a line under it says so. A choice from the open list or by touch still saves at once. Focus stays on the picker after the row is swapped. Commit e7f98d5.

## Retest notes
- tester 3, retest on 09f0f74: arrows and typed letters only move the choice; Enter or Tab saves once, Esc puts it back, focus stays on the picker or moves to the next row. One small leftover, not reopened: changing the same row a second time and leaving with Tab lands on 'Also move N others', which is replaced, so focus falls to the page.
