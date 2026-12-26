"""Run evaluation cases against the running app and score them.

python -m evals.run --split dev --runs 5
python -m evals.run --split heldout --runs 5
python -m evals.run --inbox                      score every case file dropped into evals/inbox/
python -m evals.run --split heldout --resume     continue a stopped or paused run without repeating a finished case
python -m evals.run --split traces --no-model    cases made from failed traces (python monitoring/ops.py export-failures)
python -m evals.run --no-model --check           CI gate: cases that need no model, compared with evals/baseline.json

Every case is saved at once, with the commit, model, prompt version and raw reply (see evals/store.py).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import time
from collections import Counter
from pathlib import Path

import httpx

from simulator.__main__ import HEADERS, ask, new_student

from .score import score, summarise
from .store import NOT_A_RESULT, Pause, Store, budget, fingerprint, version_of, when, work

HERE = Path(__file__).resolve().parent
BASELINE = HERE / "baseline.json"
REQUESTS_PER_TURN = 3   # usual need of one question; a case starts only when this much is left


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
    record = {"id": case["id"], "split": case["split"], "tags": case["tags"], "run": run, "case": fingerprint(case)}
    started = time.monotonic()
    client = None
    try:
        client = await new_student(app, case["profile"], f"eval-{stamp}-{case['id']}-{run}".lower())
        spent = Counter()
        for turns in case.get("earlier", []):  # separate conversations before the scored one
            old = (await client.post("/api/conversations", json={})).json()["conversation_id"]
            for text in turns:
                spent.update((await ask(client, old, text, f"eval-{case['id']}", None))["metadata"].get("usage") or {})
        created = await client.post("/api/conversations", json={})
        created.raise_for_status()
        reply, turn_started = {}, started
        for i, text in enumerate(case["turns"]):
            turn_started = time.monotonic()
            last = i == len(case["turns"]) - 1
            reply = await ask(client, created.json()["conversation_id"], text, f"eval-{case['id']}", case.get("fault") if last else None)
            spent.update(reply["metadata"].get("usage") or {})
            if (reply["metadata"].get("error") or {}).get("code") in NOT_A_RESULT and not case.get("fault"):
                break   # the limit, not the assistant, ended this case; it is repeated later
        # Waiting for the free plan's minute limit is not the assistant's speed.
        waited = (reply["metadata"].get("usage") or {}).get("waited_s", 0)
        seconds = round(time.monotonic() - turn_started - waited, 3)
        profile = (await client.get("/api/profile")).json()["profile"] if case["expect"].get("profile_after") else None
        meta = reply["metadata"]
        record |= score(case, reply, profile) | {"seconds": seconds, "reply": reply["content"], "error": meta.get("error"), "usage": dict(spent),
                                                 "calls": [{k: t.get(k) for k in ("name", "arguments", "ok")} for t in meta.get("tools", [])],
                                                 "cards": meta.get("cards", [])}
    except (httpx.HTTPError, RuntimeError) as exc:  # one lost connection must not lose the whole run
        record |= score(case, {}) | {"passed": False, "seconds": round(time.monotonic() - started, 3), "reply": "", "calls": [],
                                     "error": {"code": "runner_error"}, "problems": [f"runner: {type(exc).__name__}"]}
    finally:
        if client:
            await client.aclose()
    return record


async def get_health(app: str) -> dict:
    async with httpx.AsyncClient(base_url=app, headers=HEADERS, timeout=30) as probe:
        return (await probe.get("/api/health")).json()


def jobs_for(app: str, cases: list[dict], runs: int, store: Store, first: int = 1, **extra) -> list:
    """One job per case and run that has no result yet. `extra` marks the side of a comparison."""
    stamp = f"{int(time.time())}{extra.get('side', '')}"

    def job(case, run):
        async def go():
            if "no_model" not in case["tags"]:
                turns = len(case["turns"]) + sum(map(len, case.get("earlier", [])))
                await budget(lambda: get_health(app), REQUESTS_PER_TURN * turns)
            record = extra | await run_case(app, case, run, stamp)
            code = (record.get("error") or {}).get("code")
            if code in ("quota_paused", "rate_limited"):
                limits = (await get_health(app)).get("quota") or {}
                raise Pause(when(limits.get("next_test_request_in_s", 0), limits or None))
            store.add(record)
            print(f"  {len(store.records)}: {case['id']} run {run} {'pass' if record['passed'] else 'fail'} {record['seconds']}s", flush=True)
        return go
    return [job(c, n) for n in range(first, first + runs) for c in cases if not store.has(id=c["id"], run=n, case=fingerprint(c), **extra)]


def commit() -> str:
    """From Git, or from the VERSION file that scripts/make_package.py puts into a copy without Git."""
    packaged = HERE / "VERSION"
    return git("rev-parse", "--short", "HEAD") or (packaged.read_text().strip() if packaged.is_file() else "")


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
    p.add_argument("--split", choices=("dev", "heldout", "all", "traces"), default="dev")
    p.add_argument("--inbox", action="store_true")
    p.add_argument("--no-model", action="store_true", help="only cases that never reach a language model")
    p.add_argument("--only", help="comma-separated case ids")
    p.add_argument("--limit", type=int, help="only the first N cases that need a model, to estimate the time")
    p.add_argument("--runs", type=int, default=1)
    p.add_argument("--concurrency", type=int, help="default: 1 with a model, 2 without")
    p.add_argument("--resume", action="store_true", help="continue the newest matching result file")
    p.add_argument("--check", action="store_true", help="exit 1 when a number falls below evals/baseline.json")
    p.add_argument("--label", default="")
    a = p.parse_args()
    cases = load_inbox() if a.inbox else load(a.split)
    if a.no_model:
        cases = [c for c in cases if "no_model" in c["tags"]]
    if a.only:
        cases = [c for c in cases if c["id"] in a.only.split(",")]
    if a.limit:
        cases = [c for c in cases if "no_model" not in c["tags"]][:a.limit]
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
    split = "inbox" if a.inbox else a.split
    store = Store(f"{split}{'-nomodel' if a.no_model else ''}{'-' + a.label if a.label else ''}",
                  {"commit": commit(), "uncommitted_changes": changed(), "app_version": health.get("version"),
                   "split": split, "label": a.label}, version_of(health, no_model=a.no_model), resume=a.resume)
    # Cases that need no model run first, so they never wait for a limit.
    cases.sort(key=lambda c: "no_model" not in c["tags"])
    paused = await work(jobs_for(a.app, cases, a.runs, store), a.concurrency or (2 if a.no_model else 1))
    known = {(c["id"], fingerprint(c)) for c in cases}
    records = [r for r in store.records if (r["id"], r["case"]) in known and r["run"] <= a.runs]
    if not records:
        print("PAUSED before the first case.", paused)
        return 0
    summary = summarise(records)
    store.save(complete=paused is None, cases=len(cases), runs_per_case=a.runs, summary=summary)
    path = store.path
    for r in records:
        if not r["passed"] or a.inbox:
            failed = [k for k, ok in r["checks"].items() if not ok]
            print(f"{'PASS' if r['passed'] else 'FAIL'} {r['id']} run {r['run']}: {', '.join(failed + r['problems']) or 'all checks met'}")
            if a.inbox:
                print("     tools:", json.dumps(r["calls"], ensure_ascii=False)[:300], "\n     reply:", r["reply"][:300].replace("\n", " "))
    print(json.dumps({k: v for k, v in summary.items() if k != "by_tag"}, indent=1, ensure_ascii=False))
    print("saved:", path)
    if paused:
        print(f"PAUSED with {len(records)} of {len(cases) * a.runs} case runs done.", paused)
        return 0
    if a.check and (problems := check(summary)):
        print("REGRESSION\n" + "\n".join(problems))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
