"""Add the programs in db/data/new_programs.json, each taken from its official page. Existing rows are never changed.

python scripts/load_new_programs.py            runs at container start, before the scholarships and costs that refer to them
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DATA = ROOT / "db" / "data" / "new_programs.json"


def read() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def load(conn, data: dict | None = None) -> int:
    data = data or read()
    for u in data["universities"]:
        conn.execute("""INSERT INTO universities (university_id, name, country, city, website)
            VALUES (%(university_id)s, %(name)s, %(country)s, %(city)s, %(website)s) ON CONFLICT DO NOTHING""", u)
        stored = conn.execute("SELECT name FROM universities WHERE university_id = %s", (u["university_id"],)).fetchone()
        if stored["name"] != u["name"]:
            raise SystemExit(f"university id {u['university_id']} already belongs to {stored['name']}")
    added = 0
    for p in data["programs"]:
        added += conn.execute("""INSERT INTO programs (program_id, university_id, name, field, degree_level, language, duration_months,
                application_deadline, requirements, description, program_url, source_url, last_verified_at)
            VALUES (%(program_id)s, %(university_id)s, %(name)s, %(field)s, %(degree_level)s, %(language)s, %(duration_months)s,
                %(application_deadline)s, %(requirements)s, %(description)s, %(program_url)s, %(program_url)s, %(checked_at)s)
            ON CONFLICT DO NOTHING""", p).rowcount
        stored = conn.execute("SELECT name, university_id FROM programs WHERE program_id = %s", (p["program_id"],)).fetchone()
        if (stored["name"], stored["university_id"]) != (p["name"], p["university_id"]):
            raise SystemExit(f"program id {p['program_id']} already belongs to {stored['name']}")
    return added


if __name__ == "__main__":
    from mcp_server.db import connect
    with connect() as connection:
        print("new programs added:", load(connection))
        connection.commit()
