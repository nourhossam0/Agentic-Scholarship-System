"""Load db/data/program_costs.json into the database, or re-check its excerpts against the live pages.

python scripts/load_program_costs.py            replace the stored costs of the listed programs (idempotent; runs at container start)
python scripts/load_program_costs.py --check    open every official page and confirm each excerpt is still there
python scripts/load_program_costs.py --review   write docs/program_costs_review.md, the table for a human reviewer
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DATA = ROOT / "db" / "data" / "program_costs.json"
_COLUMNS = ("program_id applicant_group status amount currency period academic_year semester_contribution note source_url excerpt checked_on").split()


def read() -> list[dict]:
    return json.loads(DATA.read_text(encoding="utf-8"))["costs"]


def load(conn, costs: list[dict] | None = None) -> int:
    """A cost is stored only when id, university and program name all match, so a renumbered catalogue cannot get wrong fees."""
    costs = read() if costs is None else costs
    known = {r["program_id"]: (r["university"], r["name"]) for r in conn.execute(
        "SELECT p.program_id, u.name AS university, p.name FROM programs p JOIN universities u USING (university_id)")}
    accepted = [c for c in costs if known.get(c["program_id"]) == (c["university"], c["program"])]
    conn.execute("DELETE FROM program_costs WHERE program_id = ANY(%s)", ([c["program_id"] for c in accepted],))
    for c in accepted:
        conn.execute(f"INSERT INTO program_costs ({', '.join(_COLUMNS)}) VALUES ({', '.join(f'%({k})s' for k in _COLUMNS)})", c)
    for c in costs:
        if c not in accepted:
            print(f"skipped, program {c['program_id']} is not '{c['program']}' at {c['university']}")
    return len(accepted)


def check() -> int:
    from research_engine.retrieval import retrieve_content
    from scripts.load_scholarships import plain

    problems = 0
    for url in dict.fromkeys(c["source_url"] for c in read() if c["excerpt"]):
        page = retrieve_content(url)
        text = plain(page.content or "") if page.success else None
        missing = [c for c in read() if c["source_url"] == url and (text is None or c["excerpt"] not in text)]
        problems += bool(missing)
        print(f"{'UNREACHABLE' if text is None else 'CHANGED' if missing else 'OK':12}{url}" + (f"  ({page.error})" if text is None else ""))
    return problems


def review() -> None:
    from mcp_server.costs import GROUP_TEXT, describe
    from mcp_server.db import connect

    with connect() as conn:
        old = {r["program_id"]: r for r in conn.execute("SELECT program_id, tuition_amount, tuition_currency FROM programs")}
    lines = ["# Program cost review", "", "Old is the value in the database before this change. Every new value was copied from the linked official page. "
             "Tell us the id of each row that is wrong.", "", "| Id | Program | University | For | Old | New | Official source and wording | Note |",
             "|---|---|---|---|---|---|---|---|"]
    for c in read():
        o = old.get(c["program_id"]) or {}
        before = f"{float(o['tuition_amount']):,.0f} {o['tuition_currency']}" if o.get("tuition_amount") is not None else "empty"
        quote = f": \"{c['excerpt']}\"" if c["excerpt"] else ""
        cells = [c["program_id"], c["program"], c["university"], GROUP_TEXT[c["applicant_group"]], before, describe(c),
                 f"[page]({c['source_url']}){quote}", c["note"] or ""]
        lines.append("| " + " | ".join(str(x).replace("|", "/") for x in cells) + " |")
    from scripts.load_new_programs import read as new_programs
    new = new_programs()
    names = {u["university_id"]: u["name"] for u in new["universities"]}
    lines += ["", "## New programs", "", "These programs are not in the database yet. Their fees are in the table above.", "",
              "| Id | Program | University | Months | Deadline | Entry requirements (official wording) | Source |", "|---|---|---|---|---|---|---|"]
    lines += [f"| {p['program_id']} | {p['name']} | {names[p['university_id']]} | {p['duration_months']} | {p['deadline_status'].replace('_', ' ')} | "
              + p["requirements"].replace("\n", " ").replace("|", "/") + f" | [page]({p['program_url']}) |" for p in new["programs"]]
    target = ROOT / "docs" / "program_costs_review.md"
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
            print("program costs loaded:", load(connection))
            connection.commit()
