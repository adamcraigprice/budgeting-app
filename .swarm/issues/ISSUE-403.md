# ISSUE-403: An answer stops in the middle of a sentence and is shown as if it were finished
Status: VERIFIED
Severity: S1
Owner: fixer-ai
Area: Assistant, check-ins
Tester: 4, cycle 1
Rubric: 5, 3, 8

## Persona and goal
The owner asks where their money goes, waits a minute and gets half an answer.

## Steps to reproduce
demo@example.com, new chat: "which store do i spend the most at this year".

## Expected, and what happened
Expected: a whole answer, or "The answer was cut short. Ask again".
Happened, 1 of 2 runs on GLM-5.4, after 61.1 s and $0.06: the answer ends "Two things worth knowing: / Your biggest payees aren't stores: Northdale Student Rentals (rent) at $4680.00 over 6". Nothing says it's cut off, and it's saved that way. The last call used exactly 4,000 output tokens, the chat's cap: the model's thinking counts in it. Screenshot: t4/shots/k-cutoff.png.
The same cause on another task: MiniMax M4 used all 3,000 tokens of the weekly check-in on thinking and returned nothing, 2 of 2 times (20 and 24 s). The app then quietly keeps its template text, so the person pays for nothing each week.

## Suspected files and cause
The providers already return `finish_reason` (`apps/ai/providers/openai_compatible.py`, `anthropic_messages.py`), but nothing reads it: `chat._converse()` returns any text that isn't blank. When it's "length" (or "max_tokens"): ask once more for a short answer from what was found, else show the text with a plain note. Give models that think more room on OpenCode Go (`routing.TASKS`; only used tokens are charged). For summaries, `checkins.write_prose()` would otherwise also accept a text cut mid-sentence.

## History
- cycle 1: logged (server at e77385e, GLM-5.4 on OpenCode Go unless said otherwise)
- fixer-ai, b57bfac: the reply's finish_reason now reaches the chat (Result.cut_off). Cut off: asked once more for a short, whole answer from what was found; cut off again (or on the last step): shown with "This answer was cut short. Ask again, or ask for one part of it." Models that think first get 6,000 tokens instead of 4,000 (chat) and 3,000 (check-ins), and a cut-off check-in keeps the template. Tested with fake replies for both providers' reasons; it can't be forced live, and the question that caused it needs far less now (ISSUE-405).
- tester 4, retest at a273b3f with fake answers, no live AI: cut off once: asked again for a short answer, and only the whole one shows. Cut off twice: the text, "...", then "This answer was cut short. Ask again, or ask for one part of it." Page and panel, 390 and 1280. Screenshot t4/shots/r-cut_off_for_good.png.
