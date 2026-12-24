# ISSUE-105: "How much did I spend on food?" gets the pieces but no total
Status: IN_PROGRESS
Severity: S2
Owner: fixer-ai
Area: Assistant
Tester: 1, cycle 1
Rubric: 5, 3

## Persona and goal
Sam's first question ever, typed in Home's ask box.

## Steps to reproduce
1. sam.shop@example.com with the three sample files imported (any user with Groceries and Dining spending this month), AI on.
2. Home, ask box: "how much did I spend on food this month?"
3. In a new chat: "How much did I spend on food and coffee in December in total?"

## Expected, and what happened
Expected: one number, $482.24 (Groceries $323.73 + Dining $158.51), then the split. Dates in words.
Happened: 2 of 2 times no total. First: "I can't total those two for you, but that's everything filed under food." Second, after 27 seconds: "The app doesn't show one combined 'food and coffee' total, so here are the pieces." Same habit with cash ("Available cash: $1,850.25 and $793.30 in the two chequing accounts, and $5,200.50 in savings"). The answers also say "(2026-12-01 to 2026-12-24)" and "on 2026-12-23". Screenshots: t1/shots/j3-answer1.png, t1/shots/j3q-0.png.

## Suspected files and cause
The prompt rightly forbids the model from doing maths, but no tool gives it a total over several categories (or accounts), so it says it can't. `apps/ai/chat.py` / `apps/ai/prompt_data.py` spending tool: accept several categories and return their sum worked out in Python. The ISO dates come from the tool's data and there's no rule to write them in words.

## History
- cycle 1: logged
