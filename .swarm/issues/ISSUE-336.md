# ISSUE-336: Small slips in the text: a space before a full stop, "1 balance... They're left out"
Status: VERIFIED
Severity: S3
Owner: fixer-small
Area: Terms, Runway, Import
Tester: 3, cycle 1
Rubric: 3, 11

## Persona and goal
The owner reads the small print.

## Steps to reproduce
demo@example.com. Terms page (Living on your savings), Runway page, and an import card for a file already imported.

## Expected, and what happened
Happened:
- Terms: "$14,653.02 ." with a space before the full stop.
- Runway: "1 USD balance has no exchange rate yet. They're left out." One balance, then "They're".
- Import card: "30 already there" said twice on the same card.

## Suspected files and cause
Whitespace in the Terms template, a missing plural form on Runway, and the import file card's two counts.

## History
- cycle 1: logged

## Also seen
- tester 2, cycle 1 (1280, light), more slips: the message after a one-off choice is "Saved whether it's one-off spending."; a card number typed in a merchant or note says "Use the last 4 digits field", and those forms have no such field (apps/core/validators.py line 15); "This category already has a budget." has no link to that budget; "2000 transactions" next to "2,000 transactions" on the import pages.
- fixer 6: fixed in 689c8fc: the full stop, "It's left out", the one-off message, the account-number message, and a link to the budget a category already has. The import card and "2000 transactions" are on import pages: not checked here.

## Retest notes
- tester 3, retest on 09f0f74: still fails: the import card for a file already imported says it twice, one line under the other: '33 of these transactions are already there' (apps/imports/intake.py line 201) and '33 of these look like they're already there, so they'll start unticked.' (templates/imports/partials/intake.html line 107). Keep the second. t3/shots/rjm.png, right. The rest is fixed: no space before the full stop on the term pages, 'They're left out' now follows more than one thing, the one-off message, the card number message, and 'Edit the Groceries budget instead'.
- fixer 7: fixed in f3a5239. The first line now says why the account was picked ("It matches transactions in this account"); the count is only in the second.
- tester 3, retest on 7e5c422: cibc-visa-2026-12.csv again at 390: 'It matches transactions in this account', and the count (30) only in the second line.
