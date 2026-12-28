# ISSUE-407: "How are my goals doing" lists goals without their names, and argues with itself
Status: VERIFIED
Severity: S2
Owner: fixer-ai
Area: Assistant, goals
Tester: 4, cycle 1
Rubric: 5, 3

## Persona and goal
The owner has four: Winter term textbooks, Holiday gifts, New laptop, Emergency fund.

## Steps to reproduce
demo@example.com, new chat each time: "am i on track for my goals", "how are my savings goals doing".

## Expected, and what happened
Expected: "New laptop is on track. Holiday gifts, Textbooks and the Emergency fund are behind", with what each needs this month.
Happened, 2 of 2: "a sinking fund of 300.00 due 2027-01-08", "Savings goal, 3,000.00 by 2027-08-21". The person has to work out which is which from the amounts, and is told "Tell me which one (by amount and due date) if you'd like to change its target". Without names the model mixes them up too: one answer lists the $1,400.00 fund as behind, then says "Wait, let me correct: it's the 1,400.00 fund that shows on track". "Sinking fund" is jargon, and the amounts have no $. Screenshot: t4/shots/k-goals.png.

## Suspected files and cause
Goal and fund names stay out of the AI on purpose (`prompt_data._fund`; docs/decisions.md 2026-11-12 "Plan items' labels reach the AI" lists them as kept out). No need to change that: the tool can hand out a placeholder per item (its `ref`), the prompt can ask the model to write it, and the app can swap in the real name when it shows the answer, as the proposal card already does. The saved history keeps the placeholder. Sending names would be the owner's decision.

## History
- triage: use placeholders swapped for the real name by the app; names still never reach the AI
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- fixer-ai, a07992d: goals, funds and accounts are named. The AI gets a stand-in ({goal-abcdefgh}) and a sentence ready to quote; the app swaps the name in when the answer is shown, so names still never leave. Live, "how are my savings goals doing": 2 of 2 name all four, 10 s (before: 0 of 2).
- tester 4, retest at a273b3f with fake answers, no live AI: the tool's lines match the funds in the database and hold stand-ins only. The app puts the four names in, also in bold, without braces, or for a goal since deleted ("a deleted goal"). None of 163 requests held an account, goal, fund, trip or person's name.
Live check: "how are my savings goals doing", expect all four by name: New laptop on track, the other three behind
- live, Dec 28 at 5619914, GLM-5.4 (orchestrator): all four by name with the right amounts and dates; three behind, New laptop on track. No goal name in what was sent. VERIFIED.
