# ISSUE-325: Some mistakes are explained in the framework's words
Status: VERIFIED
Severity: S3
Owner: fixer-shell
Area: Forms
Tester: 3, cycle 1
Rubric: 3

## Persona and goal
The owner types a negative amount.

## Steps to reproduce
demo@example.com. Amount -5 on /budgets/new/, /budgets/funds/new/, /planning/goals/new/, /planning/income/new/ and /planning/expenses/new/.

## Expected, and what happened
Expected: the good wording already on Add a transaction: "Enter an amount above zero."
Happened: "Ensure this value is greater than or equal to 0.01.", and on other fields the same with 2000, 2009 or 10000.

## Suspected files and cause
Django's default `MinValueValidator` and `MaxValueValidator` messages. One place to change them: the shared form base class.

## History
- cycle 1: logged

## Also seen
- tester 2, cycle 1 (1280, light): the scenario form says "Ensure this value is less than or equal to 100." for a cut of 150%.
- fixer 7: amounts below a cent say "Enter an amount above zero.", other limits "Enter 2000 or more." / "Enter 100 or less.", on every form in the app (core/form_errors.py); too many decimals and too long a text are in plain words too. Commit 920441d.

## Retest notes
- tester 3, retest on 09f0f74: -5 on budgets, funds, goals, income and expenses: 'Enter an amount above zero.'
