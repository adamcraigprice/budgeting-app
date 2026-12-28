# ISSUE-405: The assistant ranks my stores wrong, after a minute, and says the ones it skipped are "all small"
Status: VERIFIED
Severity: S1
Owner: fixer-ai
Area: Assistant, purchases by merchant and by size
Tester: 4, cycle 1
Rubric: 5, 4, 9

## Persona and goal
The owner asks two everyday questions: my top stores, and my biggest purchases.

## Steps to reproduce
demo@example.com, new chat each time:
1. "which store do i spend the most at this year" (2 runs on GLM-5.4)
2. "biggest purchases this year"

## Expected, and what happened
True answers, from the database: T&T Supermarket $872.68, Presto $720.00, Food Basics $645.71, Farm Boy $615.71, Phone $450.00, Tim Hortons $385.53, No Frills $384.21, Zehrs $365.33. Biggest purchases: tuition $6,950.00, then four rents of $1,250.00 (May to August).
Happened:
- Stores, 2 of 2 wrong after first place: T&T, Food Basics, then Tim Hortons "next". One run adds "I didn't pull separate totals for Farm Boy, No Frills or Presto Autoload, but their individual charges are all small". 61 s and 47 s, 5 calls, $0.06 and $0.08 (other questions: 8 to 12 s, about $0.01). The first was also cut off (ISSUE-403).
- Biggest purchases, 1 run, 29 s, 5 calls: tuition, a $286.40 flight, then a whole trip, and "Rent is larger than the flight ... 780.00 CAD ... each month". The $1,250.00 rents are missed, and it says it "didn't go through every other category".
- Other models on the stores question: MiniMax M4 had it right except for Presto (44 s, $0.06); Qwen4 Max and GLM-5.3 Flash missed Farm Boy, Presto and No Frills; MiniMax M3.1 Flash gave up ("looked things up 5 times and still had no answer").

## Suspected files and cause
`find_transactions` only returns the newest 50 rows, so the model guesses merchant names and searches one at a time. Add to it (or as a small read tool) a sort by amount, and totals by merchant for a period, worked out in Python. Trends already has top merchants (`apps/insights/charts.py`).

## History
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- fixer-ai, 6a175ce: get_spending now ranks the top merchants and the biggest purchases over every row, in Python, for a period or since a day; find_transactions has largest_first. Live, before: stores 0 of 2 right after first place (47 and 61 s, 5 calls, $0.06 to $0.08); biggest purchases wrong (29 s, 5 calls). After: stores 2 of 2 right (T&T $872.68, then Food Basics, Farm Boy), 8.8 and 10.5 s, 2 calls; biggest purchases 2 of 2 right (tuition, then the $1,250.00 rents), 11.2 and 16.6 s, 2 calls, about $0.01 each. Eval cases top-store and biggest-purchases.
- tester 4, retest at a273b3f with fake answers, no live AI: the tool's top merchants and biggest purchases for the year match the database row for row (T&T $872.68, Presto $720.00, Food Basics $645.71, Farm Boy $615.71; tuition $6,950.00, then four rents of $1,250.00), total $25,087.53.
Live check: "which store do i spend the most at this year", expect T&T $872.68, then Food Basics $645.71 and Farm Boy $615.71 (Presto $720.00 second if transit counts)
Live check: "biggest purchases this year", expect tuition $6,950.00, then the four $1,250.00 rents
- live, Dec 28 at 5619914, GLM-5.4 (orchestrator): T&T $872.68 (18 purchases, right) first, with tuition and rent named as bigger but not stores, 9.7 s. Biggest purchases: tuition, then the four $1,250.00 rents, 10.4 s; the list stops at ten, so it leaves out the March rent of $780.00. VERIFIED.
