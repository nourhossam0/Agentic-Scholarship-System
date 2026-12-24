"""Run evaluation cases against the running app and score them.

python -m evals.run --split dev --runs 5
python -m evals.run --split heldout --runs 5
python -m evals.run --inbox                      score every case file dropped into evals/inbox/
python -m evals.run --no-model --check           CI gate: cases that need no model, compared with evals/baseline.json

Every run is saved with the commit, model, prompt version and raw replies in evals/results/.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from simulator.__main__ import HEADERS, ask, new_student

from .score import score, summarise

HERE = Path(__file__).resolve().parent
BASELINE = HERE / "baseline.json"


def load(split: str) -> list[dict]:
    names = ("dev", "heldout") if split == "all" else (split,)
    return [c | {"split": n} for n in names for c in json.loads((HERE / "cases" / f"{n}.json").read_text(encoding="utf-8"))["cases"]]


def load_inbox() -> list[dict]:
    cases = []
    for path in sorted((HERE / "inbox").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for i, c in enumerate(data["cases"] if isinstance(data, dict) and "cases" in data else data if isinstance(data, list) else [data]):
            c = {"id": f"{path.stem}-{i}", "tags": ["inbox"], "profile": {}, "split": "inbox", **c}
            c["expect"] = {"tools": [], **c.get("expect", {})}
            cases.append(c)
    return cases


async def run_case(app: str, case: dict, run: int, stamp: str) -> dict:
    record = {"id": case["id"], "split": case["split"], "tags": case["tags"], "run": run}
    started = time.monotonic()
    client = None
    try:
        client = await new_student(app, case["profile"], f"eval-{stamp}-{case['id']}-{run}".lower())
        for turns in case.get("earlier", []):  # separate conversations before the scored one
            old = (await client.post("/api/conversations", json={})).json()["conversation_id"]
            for text in turns:
                await ask(client, old, text, f"eval-{case['id']}", None)
        created = await client.post("/api/conversations", json={})
        created.raise_for_status()
        reply, turn_started = {}, started
        for i, text in enumerate(case["turns"]):
            turn_started = time.monotonic()
            last = i == len(case["turns"]) - 1
            reply = await ask(client, created.json()["conversation_id"], text, f"eval-{case['id']}", case.get("fault") if last else None)
        seconds = round(time.monotonic() - turn_started, 3)
        profile = (await client.get("/api/profile")).json()["profile"] if case["expect"].get("profile_after") else None
        meta = reply["metadata"]
        record |= score(case, reply, profile) | {"seconds": seconds, "reply": reply["content"], "error": meta.get("error"),
                                                 "calls": [{k: t.get(k) for k in ("name", "arguments", "ok")} for t in meta.get("tools", [])],
                                                 "cards": meta.get("cards", [])}
    except (httpx.HTTPError, RuntimeError) as exc:  # one lost connection must not lose the whole run
        record |= score(case, {}) | {"passed": False, "seconds": round(time.monotonic() - started, 3), "reply": "", "calls": [],
                                     "error": {"code": "runner_error"}, "problems": [f"runner: {type(exc).__name__}"]}
    finally:
        if client:
            await client.aclose()
    return record


async def run_all(app: str, cases: list[dict], runs: int, concurrency: int, tag: str = "") -> list[dict]:
    gate, stamp = asyncio.Semaphore(concurrency), f"{int(time.time())}{tag}"

    async def one(case, run):
        async with gate:
            return await run_case(app, case, run, stamp)
    return await asyncio.gather(*(one(c, n) for n in range(1, runs + 1) for c in cases))


def git(*args: str) -> str:
    try:
        return subprocess.run(["git", *args], capture_output=True, text=True, cwd=HERE, timeout=10).stdout.strip()
    except OSError:
        return ""


def changed() -> bool:
    """Uncommitted changes, apart from result files."""
    return bool(git("status", "--porcelain", "--", ":/", ":(exclude,top)evals/results"))


def check(summary: dict) -> list[str]:
    """Regressions against the committed baseline. Better results never fail."""
    base = json.loads(BASELINE.read_text(encoding="utf-8"))
    return [f"{k}: {summary['overall'][k]} is below the baseline {v}" for k, v in base["minimum"].items() if (summary["overall"][k] or 0) < v]


async def main() -> int:
    p = argparse.ArgumentParser(prog="evals.run", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--app", default="http://127.0.0.1:8000")
    p.add_argument("--split", choices=("dev", "heldout", "all"), default="dev")
    p.add_argument("--inbox", action="store_true")
    p.add_argument("--no-model", action="store_true", help="only cases that never reach a language model")
    p.add_argument("--only", help="comma-separated case ids")
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--concurrency", type=int, default=2)
    p.add_argument("--check", action="store_true", help="exit 1 when a number falls below evals/baseline.json")
    p.add_argument("--label", default="")
    a = p.parse_args()
    cases = load_inbox() if a.inbox else load(a.split)
    if a.no_model:
        cases = [c for c in cases if "no_model" in c["tags"]]
    if a.only:
        cases = [c for c in cases if c["id"] in a.only.split(",")]
    if not cases:
        print("No cases selected.")
        return 2
    async with httpx.AsyncClient(base_url=a.app, headers=HEADERS, timeout=30) as probe:
        health = (await probe.get("/api/health")).json()
        faults = (await probe.get("/api/demo/faults")).status_code == 200
    if not faults:
        cases = [c for c in cases if not c.get("fault")]
        print("Fault injection is off; fault cases are skipped.")
    if not a.no_model and not health["llm"].get("model") and any("no_model" not in c["tags"] for c in cases):
        print("The configured model is not reachable. Use --no-model, or set LLM_API_KEY.")
        return 2
    started = datetime.now(timezone.utc)
    records = await run_all(a.app, cases, a.runs, a.concurrency)
    summary = summarise(records)
    result = {"started_at": started.isoformat(timespec="seconds"), "commit": git("rev-parse", "--short", "HEAD"), "uncommitted_changes": changed(),
              "model": None if a.no_model else health.get("model"), "prompt_version": health.get("prompt_version"), "app_version": health.get("version"),
              "split": "inbox" if a.inbox else a.split, "cases": len(cases), "runs_per_case": a.runs, "label": a.label, "summary": summary}
    folder = HERE / "results"
    folder.mkdir(exist_ok=True)
    path = folder / f"{started:%Y%m%dT%H%M%SZ}-{result['split']}{'-nomodel' if a.no_model else ''}{'-' + a.label if a.label else ''}.json"
    path.write_text(json.dumps(result | {"records": records}, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in records:
        if not r["passed"] or a.inbox:
            failed = [k for k, ok in r["checks"].items() if not ok]
            print(f"{'PASS' if r['passed'] else 'FAIL'} {r['id']} run {r['run']}: {', '.join(failed + r['problems']) or 'all checks met'}")
            if a.inbox:
                print("     tools:", json.dumps(r["calls"], ensure_ascii=False)[:300], "\n     reply:", r["reply"][:300].replace("\n", " "))
    print(json.dumps({k: v for k, v in summary.items() if k != "by_tag"}, indent=1, ensure_ascii=False))
    print("saved:", path)
    if a.check and (problems := check(summary)):
        print("REGRESSION\n" + "\n".join(problems))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
