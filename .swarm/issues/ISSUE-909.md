# ISSUE-909: "Rent is $900 from January", then "and $950 from July": the first change is closed
Status: VERIFIED
Severity: S2
Owner: fixer-ai
Area: Assistant, proposal cards
Tester: release review for v1.6 (read in the code at b77e1c5)

## What happens and where
`about` matches the row only (`proposals.py:260`, `kinds/planning.py:342`, goals, `banking.py:217` and `:361`, `terms.py:284`, `trips.py:146`), so a different change to the same thing replaces the earlier card.

## Expected
An update replaces an earlier one only when they change the same field from the same date.

## History
- release review: logged
- fixer-ai, real: 8 of 8 pairs of different changes to one thing (rent from two dates, an amount then a category, a goal's amount then its date, an account, two balances, a term, a trip) closed the first. An update now replaces an earlier one only when both change the same field from the same date; the same values from another date is a corrected date, and no date said is a correction, so "no, 16", "make it 950 instead" and a new date still leave one card (12 cases). Two things keeping both needed: the January raise splits the item, so the July one now follows the part that goes on (it said no payments are left), and a change without a date (a category) goes for the later part too, said on the card. Adjust no longer counts what you left as it was as a change. Known limit: a correction that changes the amount and the date at once leaves two cards.
- numbered ISSUE-902 at first, by mistake: commit cc8dce0 calls it that
- retest at febbe0d (orchestrator): the phone bill at $50 from January and $55 from July are two cards, "no, 56" replaces only July's, and confirming both gives $45, $50 and $56 on the right dates. VERIFIED.
- live, Dec 28 at 5619914, GLM-5.4 (orchestrator): the phone bill at $50 from January, "and to $55 from july", "no, 56": two cards wait, $50 from Jan 3 and $56 from Jul 3, and the $55 one says it was replaced.
