"""Load db/data/scholarships.json into the database, or re-check its excerpts against the live pages.

python scripts/load_scholarships.py            upsert by slug (idempotent; runs at container start)
python scripts/load_scholarships.py --check    fetch every official page and confirm each excerpt is still there
python scripts/load_scholarships.py --review   write docs/scholarship_review.md, a checklist for a human reviewer
"""
from __future__ import annotations

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DATA = ROOT / "db" / "data" / "scholarships.json"

UPSERT = """
INSERT INTO scholarships (slug, university_id, name, provider, coverage, amount, currency, amount_period, study_countries, study_levels,
    cycle, cycle_status, opens_on, application_deadline, deadline_note, note, application_url, source_url, conditions, evidence,
    verification_status, confirmed_by, confirmed_on, last_verified_at, scope)
VALUES (%(slug)s, (SELECT university_id FROM universities WHERE name = %(university)s ORDER BY 1 LIMIT 1), %(name)s, %(provider)s,
    %(coverage)s, %(amount)s, %(currency)s, %(amount_period)s, %(study_countries)s, %(study_levels)s, %(cycle)s, %(cycle_status)s,
    %(opens_on)s, %(application_deadline)s, %(deadline_note)s, %(note)s, %(application_url)s, %(source_url)s, %(conditions)s::jsonb,
    %(evidence)s::jsonb, %(status)s, %(confirmed_by)s, %(confirmed_on)s, %(retrieved_at)s, %(scope)s)
ON CONFLICT (slug) DO UPDATE SET {}, updated_at = now()"""
_COLUMNS = ("university_id name provider coverage amount currency amount_period study_countries study_levels cycle cycle_status opens_on "
            "application_deadline deadline_note note application_url source_url conditions evidence verification_status confirmed_by "
            "confirmed_on last_verified_at scope").split()


def plain(text: str) -> str:
    """Page text without Markdown link targets and emphasis, so excerpts compare on words only."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return re.sub(r"\s+", " ", re.sub(r"[*\\_]+", "", text)).strip()


def read() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def load(conn, data: dict | None = None) -> int:
    data = data or read()
    retrieved = {s["url"]: s["retrieved_at"] for s in data["sources"].values()}
    sql = UPSERT.format(", ".join(f"{c} = EXCLUDED.{c}" for c in _COLUMNS))
    for s in data["scholarships"]:
        source = s["evidence"]["coverage"]["source_url"]
        confirmed = bool(s["confirmed_by"] and s["confirmed_on"])
        conn.execute(sql, s | {"source_url": source, "retrieved_at": retrieved[source], "conditions": json.dumps(s["conditions"]),
                               "evidence": json.dumps(s["evidence"]), "scope": s.get("scope", "university" if s["university"] else "general"),
                               "status": "human_confirmed" if confirmed else "source_text_matched"})
    return len(data["scholarships"])


def excerpts(data: dict) -> dict[str, list[tuple[str, str]]]:
    by_url: dict[str, list[tuple[str, str]]] = {}
    for s in data["scholarships"]:
        for item in [*s["evidence"].values(), *s["conditions"]]:
            by_url.setdefault(item["source_url"], []).append((s["slug"], item["excerpt"]))
    return by_url


def check() -> int:
    from research_engine.retrieval import retrieve_content

    def one(item):
        url, wanted = item
        try:
            page = retrieve_content(url)
            text = plain(page.content or "") if page.success else None
        except Exception as exc:  # noqa: BLE001 - one unreachable page must not stop the report
            return url, None, type(exc).__name__
        return url, None if text is None else [w for w in wanted if plain(w[1]) not in text], None if page.success else str(page.error)

    problems = 0
    with ThreadPoolExecutor(8) as pool:
        for url, missing, error in pool.map(one, excerpts(read()).items()):
            state = "UNREACHABLE" if missing is None else "CHANGED" if missing else "OK"
            problems += state != "OK"
            print(f"{state:12}{url}" + (f"  ({error})" if error else ""))
            for slug, excerpt in missing or []:
                print(f"    {slug}: {excerpt[:120]}")
    return problems


def review() -> None:
    lines = ["# Scholarship source review", "",
             "For each scholarship: open the link, compare every line with the page, then set `confirmed_by` and `confirmed_on` in "
             "`db/data/scholarships.json`. If a line is wrong, correct it and copy the new excerpt. Until then the app labels the record "
             "as not yet confirmed by a person.", ""]
    for s in read()["scholarships"]:
        lines += [f"## {s['name']}", "", f"- Status: {'confirmed by ' + s['confirmed_by'] if s['confirmed_by'] else 'not confirmed'}"]
        rows = [("Coverage: " + s["coverage"], s["evidence"]["coverage"]),
                ("Deadline: " + " ".join(filter(None, [s["application_deadline"], s["deadline_note"]])), s["evidence"]["deadline"]),
                *[(c["label"], c) for c in s["conditions"]]]
        lines += [f"- [ ] {label}  \n  \"{e['excerpt']}\" ([source]({e['source_url']}))" for label, e in rows]
        lines += [f"- [ ] Note: {s['note']}"] if s["note"] else []
        lines.append("")
    target = ROOT / "docs" / "scholarship_review.md"
    target.parent.mkdir(exist_ok=True)
    target.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(target)


if __name__ == "__main__":
    if "--check" in sys.argv:
        raise SystemExit(1 if check() else 0)
    if "--review" in sys.argv:
        review()
    else:
        from mcp_server.db import connect
        with connect() as connection:
            print("scholarships loaded:", load(connection))
            connection.commit()
