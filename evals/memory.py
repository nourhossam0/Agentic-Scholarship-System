"""Compare ways to retrieve earlier look-ups by recall@k, on the real SQL. python -m evals.memory

recent       the newest records, whatever the question says
fulltext     PostgreSQL full-text match only
combined     full-text match, newest first when nothing matches (what the agent used until 26 December 2026)
synonyms     as combined, and also other names of the same subject or country (what the agent uses)

All rows live in one transaction that is rolled back, so the database is left unchanged.
"""
from __future__ import annotations

import argparse
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from backend.services import memory_service as memory
from mcp_server import db

from .run import HERE, changed, git

KS = (1, 3, 5)
METHODS = {"recent": lambda user, q: memory.recent(user, 5), "fulltext": lambda user, q: memory.fulltext(user, q, 5, same=False),
           "combined": lambda user, q: memory.fulltext(user, q, 5, same=False) or memory.recent(user, 5),
           "synonyms": lambda user, q: memory.recall(user, q, 5)["memories"]}


def add_student(conn) -> int:
    student = conn.execute("INSERT INTO students (name, email) VALUES ('Memory Test', %s) RETURNING student_id", (f"memory-{uuid.uuid4().hex}@studyqa.test",)).fetchone()["student_id"]
    return conn.execute("INSERT INTO user_accounts (student_id, password_hash) VALUES (%s, 'x') RETURNING user_id", (student,)).fetchone()["user_id"]


def store(conn, user: int, records: list[dict]) -> dict[int, str]:
    """Write the records through the real write policy and return memory_id -> benchmark id."""
    ids = {}
    for r in records:
        rows = [dict(zip(("name", "university"), n.split("|"))) | {"program_id": int(r["id"][1:]) * 100 + i} for i, n in enumerate(r["names"])]
        rows = [x | {"university": {"name": x["university"]}} for x in rows]
        data = {"program": rows[0]} if r["tool"] == "eligibility" else {"programs": rows}
        chat = conn.execute("INSERT INTO conversations (user_id, title) VALUES (%s, %s) RETURNING conversation_id::text", (user, r["id"])).fetchone()["conversation_id"]
        memory.remember(user, chat, [{"name": r["tool"], "ok": True, "arguments": r["filters"], "data": data}])
        new = conn.execute("UPDATE memories SET created_at = now() - make_interval(days => %s) WHERE conversation_id = %s RETURNING memory_id", (r["days_ago"], chat)).fetchall()
        assert len(new) == 1, r["id"]
        ids[new[0]["memory_id"]] = r["id"]
    return ids


def measure(cases: dict) -> dict:
    conn = db.connect()
    db.set_connection_factory(lambda: conn)
    try:
        conn.execute("SELECT 1")
        user, other = add_student(conn), add_student(conn)
        ids = store(conn, user, cases["records"])
        store(conn, other, cases["records"])  # another student with the same history must never show up
        results = {}
        for name, find in METHODS.items():
            rows = []
            for q in cases["queries"]:
                got = [ids[m["memory_id"]] for m in find(user, q["query"])]
                want = set(q["relevant"])
                rank = next((i for i, g in enumerate(got, 1) if g in want), None)
                rows.append(q | {"returned": got, "rr": 1 / rank if rank else 0, **{f"recall@{k}": len(want & set(got[:k])) / len(want) for k in KS}})
            results[name] = rows
        return results
    finally:
        db.set_connection_factory(None)
        conn.rollback()
        conn.close()


def table(rows: list[dict]) -> dict:
    mean = lambda k, g: round(sum(r[k] for r in g) / len(g), 3)  # noqa: E731
    out = {f"recall@{k}": mean(f"recall@{k}", rows) for k in KS} | {"mrr": mean("rr", rows)}
    out["recall@3_by_group"] = {g: mean("recall@3", [r for r in rows if r["group"] == g]) for g in dict.fromkeys(r["group"] for r in rows)}
    return out


def main() -> int:
    argparse.ArgumentParser(prog="evals.memory", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    cases = json.loads((HERE / "cases" / "memory.json").read_text(encoding="utf-8"))
    rows = measure(cases)
    summary = {m: table(r) for m, r in rows.items()}
    now = datetime.now(timezone.utc)
    folder = Path(HERE / "results")
    folder.mkdir(exist_ok=True)
    path = folder / f"{now:%Y%m%dT%H%M%SZ}-memory.json"
    path.write_text(json.dumps({"started_at": now.isoformat(timespec="seconds"), "commit": git("rev-parse", "--short", "HEAD"), "uncommitted_changes": changed(),
                                "records": len(cases["records"]), "queries": len(cases["queries"]), "summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))
    print("saved:", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
