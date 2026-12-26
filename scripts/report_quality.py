"""Write docs/database_quality.md: how much of the catalogue is confirmed on official pages. Read-only.

python scripts/report_quality.py    uses DATABASE_URL (or .env)
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mcp_server.config import get_settings  # noqa: E402
from mcp_server.readiness import GAP_TEXT, PROGRAM_STATUS_TEXT  # noqa: E402

GAP = GAP_TEXT | {"verified": "The list on the official page was read completely."}
MANUAL = {
    "University of Oxford": "The site does not answer automated reading. Open each course page, section \"Fees\" and \"Entry requirements\".",
    "University of Sheffield": "The fee is loaded by a lookup form. Open the course page, section \"Fees and funding\".",
    "The University of Manchester": "The course search could not be read. Find the course page and read \"Fees\" and \"Entry requirements\".",
}


def report(conn) -> str:
    rows = conn.execute("""SELECT p.*, u.name AS university, u.country, v.status AS review, v.reason, v.requirements_status AS req, v.requirements_note AS req_note, v.official_url,
            v.checked_on, v.current_name, v.duplicate_of,
            EXISTS (SELECT 1 FROM program_costs c WHERE c.program_id = p.program_id AND c.status IN ('fee', 'no_tuition')) AS fee, EXISTS (SELECT 1 FROM program_deadlines d WHERE d.program_id = p.program_id) AS deadline,
            ARRAY(SELECT DISTINCT category FROM program_requirements r WHERE r.program_id = p.program_id) AS kinds
        FROM programs p JOIN universities u USING (university_id) LEFT JOIN program_reviews v USING (program_id) ORDER BY p.program_id""").fetchall()
    active = [r for r in rows if r["review"] == "active"]
    old = [r for r in rows if r["program_id"] <= 117]
    n = len(active)

    def line(name: str, good: int, note: str = "") -> str:
        return f"| {name} | {good} of {n} | {round(100 * good / n)}% | {note} |"

    status = Counter(r["review"] for r in rows)
    req = Counter(r["req"] for r in active)
    out = ["# Database quality", "", "Made by `python scripts/report_quality.py`. \"Official\" means: we hold a link to the official page and its exact wording.", "",
           "## Programs", "", f"{len(rows)} programs are stored: the {len(old)} of the first catalogue and {len(rows) - len(old)} added from official pages. **{n} are confirmed and shown.** "
           "The others stay in the database but are not searched, ranked or recommended.", "", "| Result of the check | Programs | Meaning |", "|---|---|---|"]
    out += [f"| {k} | {v} | {PROGRAM_STATUS_TEXT.get(k, 'Confirmed on an official page.')} |" for k, v in status.most_common()]
    out += ["", f"## Fields of the {n} active programs", "", "| Field | Official value | Share | Otherwise |", "|---|---|---|---|",
            line("Tuition or \"no tuition\"", sum(r["fee"] for r in active), "shown as \"Not verified\" and left out of budget filters"),
            line("Deadline", sum(r["deadline"] for r in active), "shown as not verified; the older date is not used"),
            line("Any admission requirement", sum(bool(r["kinds"]) for r in active), "the reason is shown, see below"),
            line("Complete requirement list", req["verified"], "never reported as \"eligible\""),
            line("Academic rule", sum("academic" in r["kinds"] for r in active)), line("Language rule", sum("language" in r["kinds"] for r in active)),
            line("Document list", sum("document" in r["kinds"] for r in active)),
            line("Language of teaching (older catalogue)", sum(bool(r["language"]) for r in active), "not re-checked for every program"),
            line("Duration (older catalogue)", sum(r["duration_months"] is not None for r in active), "not re-checked for every program"),
            "", "### Why requirements are incomplete", "", "| State | Active programs | Meaning |", "|---|---|---|"]
    out += [f"| {k} | {v} | {GAP[k]} |" for k, v in req.most_common()]
    s = conn.execute("SELECT name, provider, cycle_status, verification_status, confirmed_by, evidence FROM scholarships ORDER BY name").fetchall()
    out += ["", "## Scholarships", "", f"{len(s)} scholarships are stored. {sum(bool(x['evidence']) for x in s)} have a link and wording for coverage and dates; "
            f"{sum(not x['evidence'] for x in s)} older RWTH records keep the text of their official regulations. {sum(bool(x['confirmed_by']) for x in s)} are confirmed by a person.",
            "", "| Application state | Scholarships |", "|---|---|"]
    out += [f"| {k} | {v} |" for k, v in Counter(x["cycle_status"] for x in s).most_common()]
    out += ["", "## Decisions made without asking for each one", "", "No stored value of the first catalogue was overwritten or deleted. These records are hidden:", "", "| ID | Program | University | Decision | Reason |", "|---|---|---|---|---|"]
    out += [f"| {r['program_id']} | {r['name']} | {r['university']} | {r['review']}{' of ' + str(r['duplicate_of']) if r['duplicate_of'] else ''} | {r['reason']} |" for r in rows if r["review"] != "active"]
    out += ["", "New official names (shown next to the old name):", ""] + [f"- {r['program_id']} {r['name']}: {r['current_name']}" for r in active if r["current_name"]]
    out += ["", "## Work for a person", "", "| ID | Program | University | Missing | Where to look |", "|---|---|---|---|---|"]
    for r in active:
        gaps = [k for k, bad in (("fee", not r["fee"]), ("deadline", not r["deadline"]), ("requirements", r["req"] != "verified")) if bad]
        if "fee" in gaps or r["req"] in ("inaccessible", "extraction_failed"):
            where = MANUAL.get(r["university"]) or r["req_note"] or ""
            out.append(f"| {r['program_id']} | {r['name']} | {r['university']} | {', '.join(gaps)} | [official page]({r['official_url']}) {where} |")
    return "\n".join(out) + "\n"


def main() -> None:
    with psycopg.connect(get_settings().database_url, row_factory=dict_row) as conn:
        conn.read_only = True
        text = report(conn)
    target = ROOT / "docs" / "database_quality.md"
    target.write_text(text, encoding="utf-8", newline="\n")
    print(target)


if __name__ == "__main__":
    main()
