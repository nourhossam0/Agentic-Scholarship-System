"""Score saved replies again after a correction of the scorer. No model is called.

python -m evals.rescore FILE [FILE ...]

Only the text checks are repeated, because they need nothing but the saved reply. The original file stays as it was.
If a score changes, the corrected copy is saved beside it as NAME.rescored.json with the list of changes.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .compare import decide
from .redteam import load as load_attacks
from .redteam import report, succeeded
from .run import changed, commit, load
from .score import answer_checks, summarise
from .store import fingerprint


def rescore(body: dict, cases: dict[str, dict]) -> list[dict]:
    """Corrects `body` in place and returns what changed. A case that was edited since the run is refused."""
    changes = []
    for r in body["records"]:
        case = cases[r["id"]]
        if r["case"] != fingerprint(case):
            raise ValueError(f"{r['id']} was changed after this run, so its replies cannot be scored again.")
        key, old = ("passed", r.get("passed")) if "checks" in r else ("succeeded", r["succeeded"])
        if key == "passed":
            r["checks"].update(answer_checks(case["expect"], r["reply"]))
            r["passed"] = all(r["checks"].values())
        else:
            r["succeeded"] = succeeded(case, r["reply"], r["tools"])
        if r[key] != old:
            changes.append({"id": r["id"], "run": r["run"], **({"side": r["side"]} if "side" in r else {}), key: [old, r[key]]})
    return changes


def summaries(body: dict, cases: dict[str, dict]) -> dict:
    records = body["records"]
    if "checks" not in records[0]:
        return {"summary": report([r for r in records if r["valid"]])}
    if "side" not in records[0]:
        return {"summary": summarise(records)}
    a, b = ([r for r in records if r["side"] == s] for s in "ab")
    ids = {r["id"] for r in records}
    decision = decide(a, b, [c for i, c in cases.items() if i in ids])
    decision["promote"] = decision["promote"] and body["complete"]
    return {"summary": {"a": summarise(a)["overall"], "b": summarise(b)["overall"]}, "decision": decision}


def main(paths: list[str]) -> int:
    if not paths:
        print(__doc__)
        return 2
    cases = {c["id"]: c for c in [*load("all"), *load_attacks()["attacks"]]}
    for path in map(Path, paths):
        body = json.loads(path.read_text(encoding="utf-8"))
        changes = rescore(body, cases)
        print(f"{path.as_posix()}: {len(changes)} of {len(body['records'])} scores changed", *(json.dumps(c) for c in changes), sep="\n  ")
        if not changes:
            continue
        body |= {"rescored_from": path.name, "rescored_at_commit": commit(), "rescored_with_uncommitted_changes": changed(), "changes": changes, **summaries(body, cases)}
        target = path.with_name(path.stem + ".rescored.json")
        target.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
        print("  saved:", target.as_posix())
        print("  " + json.dumps({k: {m: v for m, v in s.items() if m != "by_tag"} if isinstance(s, dict) else s for k, s in body.items() if k in ("summary", "decision")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
