"""Vercel's build step (`[tool.vercel.scripts] build` in pyproject.toml), after it installs
requirements.txt. Vercel runs collectstatic itself.

Production builds only (VERCEL_ENV=production): migrate and create the DatabaseCache table on
Neon's direct URL (DIRECT_DATABASE_URL), since the pooled DATABASE_URL is PgBouncer in
transaction mode. Preview and local builds touch no database. Migrations never run at request
time.
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STEPS = [
    ["migrate", "--noinput"],
    ["createcachetable"],
]


def main(environ=os.environ, run=subprocess.run):
    if environ.get("VERCEL_ENV") != "production":
        print("vercel_build: not a production build, skipping migrations")
        return 0
    direct_url = environ.get("DIRECT_DATABASE_URL", "")
    if not direct_url:
        print("vercel_build: DIRECT_DATABASE_URL is not set", file=sys.stderr)
        return 1
    env = {
        **environ,
        "DJANGO_SETTINGS_MODULE": "config.settings.production",
        "DATABASE_URL": direct_url,
    }
    for step in STEPS:
        print(f"vercel_build: manage.py {step[0]}")
        result = run([sys.executable, "manage.py", *step], cwd=ROOT, env=env, check=False)
        if result.returncode != 0:
            print(f"vercel_build: manage.py {step[0]} failed", file=sys.stderr)
            return result.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
