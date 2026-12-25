# ISSUE-209: Searching for 780 doesn't find my $780.00 rent
Status: VERIFIED
Severity: S2
Owner: fixer-money
Area: Transactions search
Tester: 2, cycle 1
Rubric: 1, 2

## Persona and goal
The owner remembers the amount of a payment, not who it went to.

## Steps to reproduce
1. demo@example.com, 1280 wide, light, /transactions/.
2. Search `780`, then `$780`. Search `600`, then `$600`.
3. Search `under 5 dollars`, then `under $5`.

## Expected, and what happened
Expected: the same results with and without the dollar sign, or at least "Looking for an amount? Try $780" with a link.
Happened, twice: `780` and `600` say "No transactions match. Every word has to be in the merchant's, category's or account's name." `$600` finds 12. `42.33` works without a sign, so the rule can't be guessed. `under 5 dollars` shows the chip "under $5", so it was understood, and still finds nothing, because "dollars" has to be in a name; `under $5` finds 80.

## Suspected files and cause
`apps/transactions/search.py` line 51: "A bare whole number stays a word: 7 Eleven, Studio 54". That's a good reason, so: when a bare number matches no name, try it as an amount and show the chip. Drop "dollars", "bucks" and "CAD" after an amount. The decision of 2026-12-24 (search by fixed rules) allows both, since the answer stays the same every time.

## History
- cycle 1: logged
- fixer 6: fixed in 39ad45f. A whole number that's in no name is an amount with its own chip (780 finds the six $780.00 rents); a number in a name stays a word (7 Eleven). "dollars", "bucks" and "CAD" after an amount are part of it.
- tester 2, cycle 2: VERIFIED at f796469. 780, 600, 20 bucks, under 5 dollars and over 700 CAD find the same as with the sign, each with its chip; 7 still finds 7 Eleven and 'rent 780' the six rents.
