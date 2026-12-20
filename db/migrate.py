"""Apply db/migrations/*.sql once each, in name order, recording them in schema_migrations.

Usage:  python db/migrate.py            # apply pending migrations
        python db/migrate.py --status   # show what is applied / pending, change nothing
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_server.db import connect  # noqa: E402

MIGRATIONS = Path(__file__).resolve().parent / "migrations"


def main(status_only: bool = False) -> None:
    with connect() as conn:
        if not status_only:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS schema_migrations (
                       version text PRIMARY KEY, checksum text NOT NULL,
                       applied_at timestamptz NOT NULL DEFAULT now())""")
        exists = conn.execute("SELECT to_regclass('public.schema_migrations') IS NOT NULL AS ok").fetchone()["ok"]
        applied = {r["version"]: r["checksum"] for r in conn.execute("SELECT version, checksum FROM schema_migrations")} if exists else {}
        for path in sorted(MIGRATIONS.glob("*.sql")):
            body = path.read_text(encoding="utf-8")
            checksum = hashlib.sha256(body.encode()).hexdigest()
            if path.name in applied:
                if applied[path.name] != checksum:
                    raise SystemExit(f"{path.name} was changed after being applied; add a new migration instead")
                print(f"applied   {path.name}")
                continue
            if status_only:
                print(f"pending   {path.name}")
                continue
            with conn.transaction():
                conn.execute(body)
                conn.execute("INSERT INTO schema_migrations (version, checksum) VALUES (%s, %s)", (path.name, checksum))
            print(f"APPLIED   {path.name}")
        conn.commit()


if __name__ == "__main__":
    main(status_only="--status" in sys.argv)
