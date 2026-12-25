# ISSUE-323: Adding a coffee I paid in cash starts with picking a bank account
Status: VERIFIED
Severity: S2
Owner: fixer-cards
Area: Add a transaction
Tester: 3, cycle 1
Rubric: 1, 2, 5

## Persona and goal
The owner pays $3 in cash and wants it recorded before the bus comes.

## Steps to reproduce
demo@example.com, 390 x 844 phone, light.
1. Spending, Add a transaction. Add a few in a row.

## Expected, and what happened
Expected: amount and merchant first, the account remembered from last time, and somewhere for cash.
Happened: Account comes first, is required, starts at "Select an account" every time, and there is no cash choice or hint. The person has to pick a bank account the money didn't come from, or stop and create one. That's Spending, Add a transaction, two taps for the account, merchant, amount, Save.

## Suspected files and cause
`apps/transactions/` add form: no initial account. Start from the account last used for a typed-in entry, and put amount and merchant first. Whether to offer a Cash account is a product choice for the owner.

## History
- fixer-cards: 328aa09: the Add form ends its account list with "Cash (a new account)" while there's no open Cash account; saving makes the account and the purchase together (both audited, both or neither), a failed save makes nothing and keeps Cash picked, and the next form starts on it. With no accounts at all, Transactions offers Add a cash purchase. Not on the edit form. Same code as the assistant's card (apps/banking/cash.py). A new Cash account is never due a statement.
- fixer-cards: fixer-cards: building the owner's yes (Cash as a choice on the Add form)
- triage: fix the order and remember the last account; whether to offer a Cash account is for the owner (kept on the decision list)
- cycle 1: logged

## Also seen
- tester 4, cycle 1 (1280, light): the assistant has the same gap: "I paid $14.50 cash for lunch" asks for a bank account. Logged as ISSUE-416.
- fixer 6: fixed in f2c7752 (order) and 386e55f (account). Amount, spent or received, merchant, account, date; the account is the last one used for a typed-in entry, or the only one. The Cash account is left for the owner.

## Retest notes
- tester 3, retest on 09f0f74: amount, spent or received, merchant, account, date; after a purchase on CIBC Student Visa the next form starts on CIBC Student Visa. The Cash account stays on the owner's list.
- owner's answer, Dec 25: yes. "Cash" is a choice when adding a purchase; the account is made on first use
- retest at 83a7bc8 (orchestrator), a new person at 390: Add a cash purchase, saved without a merchant (no account made, Cash still picked), then with one: "Added Corner store. Cash is now one of your accounts", and the next form starts on Cash. VERIFIED.
