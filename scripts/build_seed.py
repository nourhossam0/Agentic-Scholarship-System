"""Export a shareable catalogue seed (schema + public catalogue rows) from DATABASE_URL. Read-only.

Student, uploaded document, account, session, conversation, application and checkpoint ROWS are never exported.
Usage: python scripts/build_seed.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from psycopg.conninfo import conninfo_to_dict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mcp_server.config import get_settings  # noqa: E402

PUBLIC_DATA = ("universities", "programs", "program_costs", "program_reviews", "program_requirements", "program_deadlines", "scholarships", "schema_migrations", "research_program_candidates",
               "research_program_observations", "research_enrichment_audit", "research_program_availability",
               "research_scholarship_evidence", "research_scholarship_regulation_audit")
LOCAL_ONLY = ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations")  # LangGraph creates these


def dump(*args: str) -> str:
    c = conninfo_to_dict(get_settings().database_url)
    env = os.environ | {"PGPASSWORD": c.get("password", ""), "PGHOST": c.get("host", "localhost"), "PGPORT": str(c.get("port", 5432)),
                        "PGUSER": c["user"], "PGDATABASE": c["dbname"], "PGCLIENTENCODING": "UTF8"}
    exe = shutil.which("pg_dump") or r"C:\Program Files\PostgreSQL\17\bin\pg_dump.exe"
    out = subprocess.run([exe, "--no-owner", "--no-acl", *args], env=env, capture_output=True, check=False)
    if out.returncode:
        raise SystemExit("pg_dump failed: " + out.stderr.decode(errors="replace")[:500])
    text = out.stdout.decode("utf-8").replace("\r\n", "\n")
    # \restrict tokens are random per run; transaction_timeout is unknown to older servers.
    return "\n".join(l for l in text.split("\n") if not l.startswith(("\\restrict", "\\unrestrict", "SET transaction_timeout")))


def main() -> None:
    target = ROOT / "db" / "seed"
    target.mkdir(exist_ok=True)
    schema = dump("--schema-only", *[f"--exclude-table={t}" for t in LOCAL_ONLY])
    data = dump("--data-only", *[f"--table=public.{t}" for t in PUBLIC_DATA])
    (target / "01_schema.sql").write_text(schema, encoding="utf-8", newline="\n")
    (target / "02_catalogue.sql").write_text(data, encoding="utf-8", newline="\n")
    print({p.name: p.stat().st_size for p in sorted(target.glob("*.sql"))})


if __name__ == "__main__":
    main()
