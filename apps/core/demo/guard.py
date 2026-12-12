"""Keeps the demo tooling (`seed_demo` and the showcase capture) off any real database. DEBUG
alone isn't enough: a developer shell can have DATABASE_URL pointing at Neon, and the demo user
is approved, active and has a password committed in the repo."""

import os

from django.conf import settings

LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1"}


def database_problem(database=None):
    """Why the demo tooling mustn't run against this database, or "" when it may: DEBUG on, not
    on Vercel, and a SQLite file or a Postgres server on this machine."""
    if not settings.DEBUG:
        return "seed_demo only runs with DEBUG on."
    if os.environ.get("VERCEL"):
        return "seed_demo never runs on Vercel."
    database = database or settings.DATABASES["default"]
    if "sqlite" in database.get("ENGINE", ""):
        return ""
    host = str(database.get("HOST") or "").strip().lower()
    if host in LOCAL_HOSTS:
        return ""
    return (
        f"seed_demo only runs against a local database, and this one is on {host}. "
        "Unset DATABASE_URL (and DIRECT_DATABASE_URL) to use the local SQLite file."
    )
