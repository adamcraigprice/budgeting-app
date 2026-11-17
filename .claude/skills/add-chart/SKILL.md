---
name: add-chart
description: Add a chart to this Django app - a Python/Decimal aggregation in apps/insights/charts.py, a DRF serializer and read-only APIView, a server-rendered table fallback, a Chart.js Alpine component in static/js/charts.js, cross-user exemptions, tests and a browser check. Use in /build when a task adds a graph (net worth over time, month-over-month, savings rate, top merchants, heatmap); not for tables-only pages or user-owned CRUD (add-owned-feature).
---

Chart to add: $ARGUMENTS

Examples to copy from: `apps/insights/` (charts, serializers, views, urls, tests/),
`templates/insights/dashboard.html` and `static/js/charts.js` (`categoryDonut`,
`spendingOverTime`, `incomeExpenses`).

1. **Numbers:** a function in `apps/insights/charts.py` (or the owning app's module) taking
   `(user, span)` and returning a dataclass. Start from `Model.objects.for_user(user)`, sum in
   Python with `Decimal` (start sums at `ZERO`), reuse `_groups` (subcategories roll into their
   parent) and `_rows` (CAD only, other currencies counted in `usd_left_out`) until FX lands.
   Spending is net expense rows, as budgets count it. Shares/percentages are computed here.
2. **Serializer:** in `serializers.py`, amounts through `amount()`/`amounts()` so they go out as
   strings; month lists extend `MonthlySerializer`.
3. **Endpoint:** a `ChartView` subclass with `serializer_class` and `compute(user, span)`, routed
   in `apps/insights/urls.py` under `api/` with a `chart_*` name. GET only; DRF settings already
   give session auth, `IsAuthenticated` and JSON only.
4. **Page:** a `<section x-data="<component>" data-url="{% url ... %}{{ api_query }}">` with a
   `<canvas x-ref="canvas" role="img" aria-label=...>`, a `<details>` "Show as table" with the same
   numbers from the view's context (`|money`), and an empty-state sentence instead of the canvas
   when there's nothing to draw. The page keeps the one page header (no links to sibling tabs:
   the section's tab row already has them).
5. **Component:** register it in `static/js/charts.js` with `chartComponent({ config(data) {...} })`.
   It only converts strings with `Number()` to draw; colours come from `colours()`/`PALETTE`.
   Simple-expression methods/getters only (Alpine CSP build), e.g. `x-on:click="showLine"`.
6. **Cross-user:** add each new route to `EXEMPT_ROUTES` in `tests/test_cross_user_access.py`
   ("request.user's numbers only") and prove it with a test that bob's rows never show up.
7. **Tests:** aggregation tests in `apps/insights/tests/test_charts.py` (refunds, subcategories,
   month edges, USD left out, empty data) and API/page tests in `test_views.py` (exact JSON with
   string amounts, 400 for a bad `?month=`, anonymous refused, POST refused, only your numbers).

Checks: `.venv/bin/python -m pytest`, `ruff check .`, `ruff format --check .`,
`bash scripts/preflight.sh`, then the browser-check skill with seeded data: the chart's
`window.Chart.getChart(canvas)` exists, toggles redraw, an empty month shows the sentence, zero
CSP/page errors, and look at the screenshot.

Gotchas:
- Never keep the Chart instance or fetched data on Alpine's reactive state (its proxies break
  Chart.js): keep them in the `chartComponent` closure. Spreading an object with getters freezes
  them; `chartComponent` copies property descriptors instead.
- `runserver --noreload` caches templates: restart the server after editing a template.
- Tests that depend on "this month" break with the date: pass a fixed `?month=` and use
  `month_containing(date(...))`.
- Don't name a synthetic series after a default category ("Other" is one; use "Everything else").
