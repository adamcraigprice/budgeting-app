---
name: write-migration
description: Write a Django migration that changes an already-committed model in this repo - a new required field or foreign key, changed choices, or a data migration that backfills or reshapes existing rows. Use in /build when a task alters existing models; not for a brand-new app's first 0001 (add-owned-feature covers that).
---

Change to migrate: $ARGUMENTS

Example: `apps/imports/migrations/0002_import_group.py` (new model, nullable FK, RunPython
backfill) and `0003_import_group_required.py` (the FK made required).

1. **Change the model.** A new field existing rows can't fill from a constant (a required FK,
   a value worked out per row) starts as `null=True`.
2. **Generate:** `timeout 60 .venv/bin/python manage.py makemigrations <app> -n <what_it_does> --noinput`.
   Without `--noinput`, a required field with no default blocks forever on a prompt.
3. **Backfill** in the same migration: add `migrations.RunPython(forwards, migrations.RunPython.noop)`
   as the last operation. In `forwards(apps, schema_editor)`, load models with
   `apps.get_model(...)`, never by import.
4. **Make it required** in a separate migration: put the final field back in the model, then write
   the `AlterField` migration by hand (copy `0003_import_group_required.py`). `makemigrations` would
   prompt again. On Postgres, altering a table in the same transaction that just filled it fails
   with "pending trigger events".
5. **Update code and tests that create rows directly**, e.g. `make_*` helpers in
   `tests/test_cross_user_access.py` and `ImportBatch.objects.create(...)` calls (grep for
   `objects.create(`), so they set the new field.

Checks:
- `timeout 60 .venv/bin/python manage.py makemigrations --check --dry-run --noinput` says "No changes detected".
- Run the backfill on real old rows: point `DATABASE_URL=sqlite:///<scratchpad>/mig.db` at a scratch file,
  `migrate`, then `migrate <app> <previous>`, insert old-shape rows (raw SQL if the model has moved on),
  `migrate` again, and check every row in `manage.py shell -c`. Delete the file afterwards.
- `.venv/bin/python -m pytest`, `bash scripts/preflight.sh` (no missing or unapplied migrations).

Gotchas:
- Historical models have no custom `save()`, properties or methods: set derived fields
  (`merchant_key`, `*_hash` blind indexes) yourself, using the same helper the model uses.
- `auto_now_add` overwrites `created_at` on create; keep the old time with a follow-up `.update()`.
- Every new row gets `user` from the row it came from (OwnedModel), never a guess.
- Ruff skips everything in `*/migrations/`, so hand-written parts get no lint: reread them.
- Migrations run only from a terminal or the production build (`DIRECT_DATABASE_URL`), never
  at request time. Don't call `migrate` from app code.
