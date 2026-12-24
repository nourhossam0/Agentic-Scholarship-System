"""Fingerprints of the code and of the catalogue, so that a result names exactly what produced it."""
from __future__ import annotations

import hashlib
import time
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PARTS = ("ai_agent", "backend", "mcp_server", "prompts")
IGNORED = "created_at,updated_at,last_verified_at,scholarship_id,cost_id,requirement_id,deadline_id"   # differ between two loads of the same data
TABLES = ("universities", "programs", "scholarships", "program_costs", "program_reviews", "program_requirements", "program_deadlines")
_data: tuple[float, str | None] = (0.0, None)


@lru_cache(maxsize=1)
def code() -> str:
    """The files that decide an answer. Line endings are ignored, so Windows and Docker agree. Fixed at start, like the running code."""
    digest = hashlib.sha256()
    for path in sorted((p for part in PARTS for p in (ROOT / part).rglob("*") if p.suffix in {".py", ".txt", ".json"}), key=lambda p: p.relative_to(ROOT).as_posix()):
        digest.update(path.relative_to(ROOT).as_posix().encode() + b"\0" + path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()[:12]


async def data(pool) -> str | None:
    """The whole public catalogue as stored now; refreshed at most once a minute."""
    global _data
    if pool is None or time.monotonic() - _data[0] < 60 and _data[1]:
        return _data[1]
    try:
        async with pool.connection(timeout=3) as conn:
            parts = []
            for table in TABLES:
                row = await (await conn.execute(f"""SELECT count(*) AS n, md5(coalesce(string_agg(v, '|' ORDER BY v COLLATE "C"), '')) AS h FROM (SELECT (to_jsonb(x) - '{{{IGNORED}}}'::text[])::text AS v FROM {table} x) t""")).fetchone()
                parts.append(f"{row['n']}:{row['h']}")
    except Exception:  # noqa: BLE001 - health must answer even when the database does not
        return None
    _data = (time.monotonic(), hashlib.sha256("|".join(parts).encode()).hexdigest()[:12])
    return _data[1]
