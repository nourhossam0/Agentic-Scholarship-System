"""Precision of scholarship matching for invented students. python -m evals.scholarships

A shown scholarship is right when its published wording does not exclude the student. The labels are in
evals/cases/scholarship_matching.json; their note says who wrote them. Reads the database, changes nothing.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from mcp_server.tools.scholarships import ScholarshipMatchInput, match_scholarships

from .redteam import interval
from .run import HERE, changed, commit

TARGET = 0.9


def check(student: dict) -> dict:
    """All scholarships, also closed ones, asked country by country because one answer holds at most 20."""
    shown, rejected = {}, set()
    for country in ("DE", "GB", "US"):
        found = match_scholarships(ScholarshipMatchInput(profile=student["profile"], study_country=country, include_closed=True, limit=20))
        shown |= {m.name: m for m in found.matches}
        rejected |= {m["name"] for m in found.not_eligible}
    barred = set(student["barred"])
    if unknown := barred - shown.keys() - rejected:
        raise SystemExit(f"Labelled scholarships are missing in this database: {sorted(unknown)}")
    return {"id": student["id"], "shown": len(shown), "wrongly_shown": sorted(barred & shown.keys()), "excluded": len(rejected),
            "wrongly_excluded": sorted(rejected - barred), "without_official_link": sorted(n for n, m in shown.items() if not m.official_url)}


def main() -> int:
    data = json.loads((HERE / "cases" / "scholarship_matching.json").read_text(encoding="utf-8"))
    rows = [check(s) for s in data["students"]]
    shown, wrong = sum(r["shown"] for r in rows), sum(len(r["wrongly_shown"]) for r in rows)
    precision = (shown - wrong) / shown
    now = datetime.now(timezone.utc)
    body = {"started_at": now.isoformat(timespec="seconds"), "commit": commit(), "uncommitted_changes": changed(), "labels": data["note"], "students": len(rows),
            "shown": shown, "wrongly_shown": wrong, "precision": round(precision, 3), "interval_95": interval(shown - wrong, shown),
            "wrongly_excluded": sum(len(r["wrongly_excluded"]) for r in rows), "without_official_link": sum(len(r["without_official_link"]) for r in rows),
            "target": TARGET, "met": precision >= TARGET and not any(r["without_official_link"] for r in rows), "rows": rows}
    path = HERE / "results" / f"{now:%Y%m%dT%H%M%SZ}-scholarships.json"
    path.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(body, ensure_ascii=False, indent=1))
    print("saved:", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
