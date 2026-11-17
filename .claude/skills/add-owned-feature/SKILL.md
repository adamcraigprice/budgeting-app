---
name: add-owned-feature
description: Build a user-owned data feature in this Django app - an OwnedModel, audited services, OwnedModelForm, scoped class-based views and templates, cross-user access cases and tests. Use in /build when a task adds a new model users create/edit/archive/delete (categories, transactions, budgets, income periods, goals); not for imports, Plaid sync, the cron or AI work.
---

Feature to build: $ARGUMENTS

Example to copy from: `apps/banking/` (models, services, forms, views, urls, tests) and `templates/banking/`.

1. **App:** new or existing `apps/<app>/` with `apps.py` (`label = "<app>"`), add it to
   `INSTALLED_APPS` in `config/settings/base.py`, include its urls in `config/urls.py` under a prefix
   that isn't `/accounts/` (allauth owns it).
2. **Model:** extend `core.models.OwnedModel`. Sensitive text is `EncryptedTextField` (+ a
   `BlindIndexField` `*_hash` if it's ever compared); amounts use `core.money.money_field()` beside
   `currency_field()`; free text a user types gets `core.validators.no_account_numbers`. A child row
   (like `BalanceSnapshot`) also gets `user` and a `clean()` that its parent has the same owner.
   Encrypted fields can't be filtered or ordered by the database: sort in Python.
3. **Migration:** `makemigrations <app>`. If you change choices or labels before committing, roll
   back (`migrate <app> zero`), delete and regenerate 0001 rather than adding a 0002.
4. **Services:** `apps/<app>/services.py`, each function takes an `actor` and wraps
   `core.services.create/update/delete`; check the parent's owner with `services.check_can_write`
   before touching child rows. Nothing else calls `.save()`.
5. **Forms:** `OwnedModelForm` for model forms; extra non-model fields go to the service separately
   (views pass `form.model_data()`). Plain `forms.Form` for small actions.
6. **Views:** `OwnedObjectMixin` first on every view with a pk; list views start from
   `Model.objects.for_user(request.user)`. `form_valid` calls the service, turns a service
   `ValidationError` into `form.add_error(None, error)`, sets a `messages.success`, redirects.
   POST-only actions (archive, delete) still answer GET with a confirm page, because the
   cross-user checker needs the owner's GET to be 200.
7. **Templates:** `templates/<app>/`, extend `base.html`, `{% load money %}` and `{{ x|money }}`
   for amounts, no inline `<script>` or `style=` (CSP). A top-level page gets a `Tab` in its
   section in `apps/core/navigation.py` (`more=True` for a rarely used one, `prefixes=` when its
   pages live outside its URL); a set-up-once page gets its path prefix in a `Group` of
   `navigation.SETTINGS` and a link on that Settings card. Use the one page header: h1, at most
   one `button primary`, a `crumb` only on pages below the list, no links to sibling tabs, an
   `empty` state with one call to action, and `card confirm` with a danger button for deletes
   (`TestPageHeaders` in `apps/core/tests/test_layout.py` checks the tab and sub-pages).
8. **Cross-user cases:** add a `make_<thing>` and a `Case` per pk route to `CASES` in
   `tests/test_cross_user_access.py` (with `post_data` for writes), and an `EXEMPT_ROUTES` reason
   for list/create routes plus an app test proving the list shows only the user's rows. If a
   Case can't see the harm (B adding a child row), add an app test that checks it.
9. **Tests** in `apps/<app>/tests/` (`alice`/`bob` fixtures in the root `conftest.py`): models
   (validation, constraints, encryption at rest), services (audit events without sensitive
   values, PermissionDenied for another user), views (each page and action).

Checks: `.venv/bin/python -m pytest`, `ruff check .`, `ruff format --check .`, migrate the local
DB, then `bash scripts/preflight.sh` passes, then run the browser-check skill on every new page.

Gotchas:
- SQLite returns decimals from a `Subquery` annotation unquantized (`50`, not `50.00`): compare
  by value in tests and always show amounts through `|money`.
- `TextChoices` title-cases auto labels (`"CAD"` shows as "Cad"): give acronyms explicit labels.
- Then do the docs steps from CLAUDE.md; log product calls you made yourself in decisions.md and
  tell the user about them.
