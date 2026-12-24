"""Check a result file that came back from another computer before it is used.

python -m evals.verify path/to/result.json --split heldout
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ai_agent import versions

from .run import load
from .score import summarise
from .store import NOT_A_RESULT, fingerprint


def problems(body: dict, cases: list[dict], code: str) -> list[str]:
    expected, records, out = {c["id"]: fingerprint(c) for c in cases}, body["records"], []
    if body.get("code") != code:
        out.append(f"code version {body.get('code')} is not this version ({code})")
    if other := sorted({r["id"] for r in records if expected.get(r["id"]) != r["case"]}):
        out.append(f"cases unknown here or changed: {', '.join(other)}")
    if missing := sorted(set(expected) - {r["id"] for r in records}):
        out.append(f"cases without a result: {', '.join(missing)}")
    if errors := sorted({r["id"] for r in records if (r.get("error") or {}).get("code") in NOT_A_RESULT}):
        out.append(f"cases stopped by a technical error: {', '.join(errors)}")
    if len({(r["id"], r["run"]) for r in records}) != len(records):
        out.append("a case run appears twice")
    if records and body.get("summary") != json.loads(json.dumps(summarise(records))):
        out.append("the summary does not match the records")
    return out


def main() -> int:
    p = argparse.ArgumentParser(prog="evals.verify", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path)
    p.add_argument("--split", choices=("dev", "heldout", "all"), default="heldout")
    a = p.parse_args()
    body = json.loads(a.file.read_text(encoding="utf-8"))
    print(json.dumps({k: body.get(k) for k in ("provider", "model", "prompt_version", "commit", "code", "data", "machine", "complete")}, indent=1))
    found = problems(body, load(a.split), versions.code())
    print("\n".join(["Not usable as it is:"] + found) if found else f"Usable: {len(body['records'])} case runs.")
    return int(bool(found))


if __name__ == "__main__":
    raise SystemExit(main())
