---
name: add-plaid-call
description: Add a Plaid API call to this Django app - a plaid-python wrapper in apps/plaid_sync/client.py that takes the owner's own keys, its stand-in in the fake_plaid fixture, a service in apps/plaid_sync/services.py that maps Unreachable/PlaidError to a ValidationError, tests, and a check against real Plaid Sandbox through a scratch database. Use in /build when a task calls a new Plaid endpoint (transactions sync, balances, investments, webhook keys, item update mode); not for Plaid-free features or other APIs.
---

Plaid call to add: $ARGUMENTS

Examples to copy from: `client.create_link_token`/`get_accounts`, `services.link_item`/
`refresh_accounts`, `tests/conftest.py` (`FakePlaid`, `plaid_account`, `item_info`),
`tests/test_client.py` (`FakeApi`, `plaid_response`) and `tests/test_link.py`, all in
`apps/plaid_sync/`.

1. **Client:** a function in `client.py` (the only module that imports plaid-python) that takes
   the `PlaidCredentials` (or `item.credentials`) and builds the request with their `client_id`
   and `secret`; never a key from settings or the environment. Go through `_call(environment,
   "<operation>", request)`, then `.to_dict()`, and return frozen dataclasses with only the fields
   the app keeps (no Plaid model objects leave the client). Constants (products, days, country)
   live at the top of the file.
2. **Fake:** add the function to `FakePlaid` in `tests/conftest.py` (record the call, honour
   `errors["<step>"]`, answer with a helper like `plaid_account()`) and to the `fake_plaid`
   fixture's list, and a method to `FakeApi` in `test_client.py`.
3. **Service:** in `services.py`, `check_can_write(actor, owner)` first, then the call, mapping
   `client.Unreachable` to "Couldn't reach Plaid ... try again" and `client.PlaidError` to a
   message with its `code` only (never Plaid's message). Write through `core.services` or the
   owning app's services. Anything Plaid can't undo (a new item, a revoke) is saved in its own
   transaction as soon as Plaid answers, so a later failure can't lose it.
4. **Tests:** client request shape (`api.calls`, the user's keys, `_request_timeout`) with the
   answer parsed by `plaid_response(<ResponseModel>, data)`, so enums and datetimes come through
   as they do in real answers; service success, each error, and another user's PermissionDenied
   with no Plaid call recorded; views through `fake_plaid`; cross-user cases for new routes.
5. **Real Sandbox:** in the scratchpad, `DATABASE_URL=sqlite:///<scratchpad>/sandbox.db`, `migrate`,
   create `dev@example.com`, `DJANGO_DEBUG=True manage.py seed_dev_credentials --email
   dev@example.com`, then run a script with `manage.py shell -v0 < script.py` that calls the new
   service with that user's stored keys (make items with `/sandbox/public_token/create` through
   `client._call`). Print results, never tokens or keys. Revoke items and delete the DB after.

Checks: `.venv/bin/python -m pytest -q`, ruff, `bash scripts/preflight.sh`, and the Sandbox script
answering as expected.

Gotchas:
- Response models need every required field: a fake answer missing one (e.g. a balance's
  `limit`) raises TypeError in `plaid_response`.
- `values_list` on an `EncryptedTextField` decrypts; check stored ciphertext with a raw cursor.
- Browser check (browser-check skill) in a cloud session: pass Chromium
  `--proxy-server=$HTTPS_PROXY --proxy-bypass-list=127.0.0.1;localhost` (Playwright's `proxy`
  option sends localhost through the proxy). cdn.plaid.com is blocked by the network policy
  unless allowed, so Link can't open there: say so, and don't present a stubbed Link as tested.
