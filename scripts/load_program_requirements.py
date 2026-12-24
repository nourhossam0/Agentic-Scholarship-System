"""Load db/data/program_requirements.json: the review of every program, admission requirements and official deadlines.

python scripts/load_program_requirements.py            replace the stored rows of the listed programs (idempotent; runs at container start)
python scripts/load_program_requirements.py --check    open every official page and confirm each excerpt is still there
python scripts/load_program_requirements.py --review   write docs/program_requirements_review.md, the table for a human reviewer
"""
from __future__ import annotations

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DATA = ROOT / "db" / "data" / "program_requirements.json"
COLUMNS = {
    "program_reviews": "program_id status reason current_name official_url source_url excerpt duplicate_of requirements_status requirements_note checked_on",
    "program_requirements": "program_id category kind applies condition applicant_group any_of summary min_value scale min_component level subjects "
                            "document_type quantity cycle source_url excerpt checked_on",
    "program_deadlines": "program_id applicant_group intake opens_on closes_on repeats_on note source_url excerpt checked_on",
}


def read() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def load(conn, data: dict | None = None) -> dict[str, int]:
    """Rows are stored only when id, university and program name all match, so a renumbered catalogue cannot get wrong facts."""
    data = read() if data is None else data
    known = {r["program_id"]: (r["university"], r["name"]) for r in conn.execute(
        "SELECT p.program_id, u.name AS university, p.name FROM programs p JOIN universities u USING (university_id)")}
    accepted = {r["program_id"] for r in data["program_reviews"] if known.get(r["program_id"]) == (r["university"], r["program"])}
    for r in data["program_reviews"]:
        if r["program_id"] not in accepted:
            print(f"skipped, program {r['program_id']} is not '{r['program']}' at {r['university']}")
    counts = {}
    for table, names in COLUMNS.items():
        columns = names.split()
        rows = [r for r in data[table] if r["program_id"] in accepted]
        conn.execute(f"DELETE FROM {table} WHERE program_id = ANY(%s)", (list(accepted),))
        for r in rows:
            values = {c: r.get(c) for c in columns}
            if table == "program_requirements":
                values |= {"applies": r.get("applies", "mandatory"), "subjects": r.get("subjects", []), "quantity": r.get("quantity", 1)}
            if table != "program_reviews":
                values["applicant_group"] = r.get("applicant_group", "all")
            conn.execute(f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join(f'%({c})s' for c in columns)})", values)
        counts[table] = len(rows)
    return counts


def check() -> int:
    from research_engine.retrieval import retrieve_content
    from scripts.load_scholarships import plain

    wanted: dict[str, set[str]] = {}
    for table in COLUMNS:
        for r in read()[table]:
            if r.get("excerpt"):
                wanted.setdefault(r["source_url"], set()).add(r["excerpt"])

    def one(url: str) -> tuple[str, str]:
        page = retrieve_content(url)
        if not page.success:
            return url, f"UNREACHABLE ({page.error})"
        text = re.sub(r"\s+", " ", plain(page.content or ""))
        return url, "OK" if all(e in text for e in wanted[url]) else "CHANGED"

    with ThreadPoolExecutor(12) as pool:
        results = list(pool.map(one, wanted))
    for url, state in results:
        print(f"{state:12}{url}")
    return sum(state != "OK" for _, state in results)


def review() -> None:
    data = read()
    lines = ["# Program and admission requirement review", "",
             "Every fact was copied from the linked official page. Tell us the id of each row that is wrong.", "", "## Programs", "",
             "| Id | Program | University | Result | Why | Requirements |", "|---|---|---|---|---|---|"]
    names = {}
    for r in sorted(data["program_reviews"], key=lambda r: r["program_id"]):
        names[r["program_id"]] = f"{r['program']}, {r['university']}"
        why = r["reason"] + (f" [page]({r['source_url']}): \"{r['excerpt']}\"" if r.get("excerpt") else "")
        lines.append("| " + " | ".join(str(x).replace("|", "/") for x in (r["program_id"], r["program"], r["university"], r["status"], why,
                                                                           r["requirements_status"] + (f": {r['requirements_note']}" if r.get("requirements_note") else ""))) + " |")
    lines += ["", "## Requirements", "", "| Id | Program | Requirement | Applies | Official source and wording |", "|---|---|---|---|---|"]
    for r in data["program_requirements"]:
        applies = r.get("applies", "mandatory") + (f": {r['condition']}" if r.get("condition") else "") + \
            (f" ({r['applicant_group'].replace('_', ' ')})" if r.get("applicant_group", "all") != "all" else "") + (f"; one of '{r['any_of']}'" if r.get("any_of") else "")
        lines.append("| " + " | ".join(str(x).replace("|", "/") for x in (r["program_id"], names[r["program_id"]], r["summary"], applies,
                                                                           f"[page]({r['source_url']}): \"{r['excerpt']}\"")) + " |")
    lines += ["", "## Deadlines", "", "| Id | Program | Intake | For | Closes | Official source and wording |", "|---|---|---|---|---|---|"]
    for r in data["program_deadlines"]:
        lines.append("| " + " | ".join(str(x).replace("|", "/") for x in (r["program_id"], names[r["program_id"]], r["intake"], r.get("applicant_group", "all"),
                                                                           r.get("closes_on") or f"{r['repeats_on']} every year", f"[page]({r['source_url']}): \"{r['excerpt']}\"")) + " |")
    target = ROOT / "docs" / "program_requirements_review.md"
    target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(target)


if __name__ == "__main__":
    if "--check" in sys.argv:
        raise SystemExit(1 if check() else 0)
    if "--review" in sys.argv:
        review()
    else:
        from mcp_server.db import connect
        with connect() as connection:
            print("requirements loaded:", load(connection))
            connection.commit()
