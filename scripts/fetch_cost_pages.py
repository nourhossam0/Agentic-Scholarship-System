"""Fetch official pages into outputs/program_costs/pages and print the sentences about fees.

python scripts/fetch_cost_pages.py URL [URL ...]        robots rules apply; a refused page stays refused
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")
from research_engine.retrieval import retrieve_content  # noqa: E402
from scripts.load_scholarships import plain  # noqa: E402

OUT = ROOT / "outputs" / "program_costs" / "pages"
MONEY = re.compile(r"tuition|semester (?:fee|contribution)|studiengeb|semesterbeitrag|gebührenfrei|per (?:credit|unit)|overseas|£ ?\d", re.I)


def path_of(url: str) -> Path:
    return OUT / (hashlib.sha256(url.encode()).hexdigest()[:16] + ".json")


def fetch(url: str) -> dict:
    path = path_of(url)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    try:
        page = retrieve_content(url)
        row = {"url": url, "final_url": page.final_url, "title": page.title, "status": page.status_code, "retrieved_at": page.retrieved_at.isoformat(timespec="seconds"),
               "error": page.error, "text": plain(page.content or "") if page.success else None}
    except Exception as exc:  # noqa: BLE001 - one page must not stop the others
        row = {"url": url, "error": type(exc).__name__, "text": None}
    OUT.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
    return row


def main() -> None:
    with ThreadPoolExecutor(6) as pool:
        for row in pool.map(fetch, sys.argv[1:]):
            print(f"\n## {row['url']}\n   {row.get('title')} | {row.get('status')} | {row.get('error') or 'ok'} | {len(row['text'] or '')} characters")
            sentences = re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ£$])| \| ", row["text"] or "")
            for s in [s.strip() for s in sentences if MONEY.search(s)][:9]:
                print("   -", s[:330])


if __name__ == "__main__":
    main()
