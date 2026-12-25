# ISSUE-114: I imported the statement it asked for, and every page still says "Import a statement to catch up"
Status: VERIFIED
Severity: S2
Area: The "bank hasn't updated" banner (Plaid stopped)
Tester: 1, cycle 1
Rubric: 2, 4, 11

## Persona and goal
The owner's BMO link stopped updating. They do what Home asks: drop a BMO statement.

## Steps to reproduce
1. demo@example.com with BMO Student Chequing linked to a Plaid bank that last updated 24 days ago with a failed update since (I made one in the test database: PlaidItem "BMO", `transactions_updated_at` Nov 30, `transactions_update_failed_at` today), and nothing newer in that account.
2. Home, Needs you: "BMO hasn't updated since Nov 30. A statement brings BMO Student Chequing up to date." Press "Import a statement", drop a BMO CSV through Dec 22, import it.
3. Open Home, then Transactions, Budgets, Plan, Accounts, Insights.

## Expected, and what happened
Expected: once the statement is in, the nagging stops, or says "caught up through Dec 22 from your statement".
Happened: Home's line is gone and Import says "updated through Dec 22", but the yellow banner on every other page keeps saying "BMO hasn't updated since Nov. 30. Import a statement to catch up." Three pages, two answers. With the owner's real, permanently stuck BMO link, that banner never goes away however often they import, so it stops meaning anything. It also writes "Nov. 30" where Home writes "Nov 30". Screenshots: t1/shots/j5-banner-after.png, t1/shots/j5-stuck-recap.png.

## Suspected files and cause
`templates/base.html` line 123 shows the banner for any PlaidItem that isn't updating; `apps/imports/coverage.py` (`behind()`, used by Home) knows the account was caught up by an import. Use coverage for the banner too.

## History
- cycle 1: logged
- fixer 5: taken
- fixer 5: f77adda. The banner uses the same rule as Home and Import (imports/coverage.py): hidden once every bank account at that bank is caught up by an import, back when one is more than 3 days behind. It stays when the bank's investments are stuck too, since a bank statement can't settle those. Dates now read 'Nov 30'.
- cycle 1 retest: after a statement through Dec 22 the banner is gone from all eight pages that had it; Import still says Plaid isn't getting new data. With a statement only through Dec 3 the banner rightly stays, but with another date than Home: ISSUE-505 (tester 1, 689c8fc)
