# ISSUE-335: Charts still animate when the phone asks for less motion
Status: VERIFIED
Severity: S3
Owner: fixer-phone
Area: Home, Trends, other charts
Tester: 3, cycle 1
Rubric: 12

## Persona and goal
Someone who gets dizzy from movement has Reduce Motion on.

## Steps to reproduce
demo@example.com, with `prefers-reduced-motion: reduce`. Open / and look at the charts, or read `Chart.defaults.animation`.

## Expected, and what happened
Expected: charts appear at once. Everything else in the app already respects the setting (no CSS animation left running).
Happened: `Chart.defaults.animation` stays at 1,000 ms.

## Suspected files and cause
`static/js/charts.js` never looks at the setting. `if (matchMedia("(prefers-reduced-motion: reduce)").matches) Chart.defaults.animation = false;`

## History
- cycle 1: logged
- 2026-12-25 fixer-phone: charts don't animate with Reduce Motion on (6ddede2).

## Retest notes
- tester 3, retest on 09f0f74: Chart.defaults.animation is false with Reduce Motion on.
