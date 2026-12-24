# ISSUE-336: Small slips in the text: a space before a full stop, "1 balance... They're left out"
Status: IN_PROGRESS
Severity: S3
Owner: fixer-money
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
- fixer 5: taken
