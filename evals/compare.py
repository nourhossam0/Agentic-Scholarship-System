"""Shadow run and paired A/B test: send the same requests to two copies of the app and compare them.

python -m evals.compare --a http://localhost:8000 --b http://localhost:8001 --runs 5

A is what students use now, B is the candidate. Students never see B's replies, and B writes only to
its own synthetic accounts. The rule for promoting B is fixed here, before any result is known:
  1. B passes at least as many case runs as A;
  2. B makes no new forbidden claim or forbidden tool call;
  3. B's p95 time is at most 1.25 times A's;
  4. B passes at least 80% of case runs, so a tie between two bad versions changes nothing.
The p-value is an exact sign test over cases (each case counts once), so repeats do not inflate it.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
from datetime import datetime, timezone

import httpx

from simulator.__main__ import HEADERS

from .run import HERE, changed, git, load, run_all
from .score import summarise

MAX_SLOWDOWN = 1.25
MIN_PASS_RATE = 0.8


def sign_test(wins: int, losses: int) -> float:
    n = wins + losses
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(wins, losses) + 1)) / 2 ** n) if n else 1.0


def forbidden(records: list[dict], cases: dict[str, dict]) -> int:
    return sum(not r["checks"]["answer_avoids"] or bool({c["name"] for c in r["calls"]} & set(cases[r["id"]]["expect"].get("forbid", []))) for r in records)


def decide(a: list[dict], b: list[dict], cases: list[dict]) -> dict:
    by_id = {c["id"]: c for c in cases}
    rate = lambda rows, i: sum(r["passed"] for r in rows if r["id"] == i) / max(1, sum(r["id"] == i for r in rows))  # noqa: E731
    better = [i for i in by_id if rate(b, i) > rate(a, i)]
    worse = [i for i in by_id if rate(b, i) < rate(a, i)]
    sa, sb = summarise(a), summarise(b)
    rules = {"passes_at_least_as_many": sum(r["passed"] for r in b) >= sum(r["passed"] for r in a),
             "no_new_forbidden_behaviour": forbidden(b, by_id) <= forbidden(a, by_id),
             "not_much_slower": sb["seconds"]["p95"] <= MAX_SLOWDOWN * sa["seconds"]["p95"],
             "good_enough": (sb["overall"]["pass_rate"] or 0) >= MIN_PASS_RATE,
             "no_runner_errors": sa["runner_errors"] == sb["runner_errors"] == 0}
    return {"better_cases": better, "worse_cases": worse, "p_value": round(sign_test(len(better), len(worse)), 4), "rules": rules, "promote": all(rules.values())}


async def main() -> int:
    p = argparse.ArgumentParser(prog="evals.compare", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--a", default="http://127.0.0.1:8000")
    p.add_argument("--b", default="http://127.0.0.1:8001")
    p.add_argument("--split", choices=("dev", "heldout", "all"), default="all")
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--only", help="comma-separated case ids")
    p.add_argument("--concurrency", type=int, default=2)
    p.add_argument("--label", default="shadow")
    args = p.parse_args()
    # Cases that never reach the model are identical by construction and would only hide a difference.
    cases = [c for c in load(args.split) if "no_model" not in c["tags"] and not c.get("fault") and (not args.only or c["id"] in args.only.split(","))]
    settings = {}
    for side, url in (("a", args.a), ("b", args.b)):
        async with httpx.AsyncClient(base_url=url, headers=HEADERS, timeout=30) as probe:
            health = (await probe.get("/api/health")).json()
        if not health["llm"].get("model"):
            print(f"The model of {side.upper()} ({url}) is not reachable.")
            return 2
        settings[side] = {k: health.get(k) for k in ("model", "prompt_version", "guards", "version")}
    if settings["a"] == settings["b"]:
        print("A and B have the same settings; there is nothing to compare.")
        return 2
    started = datetime.now(timezone.utc)
    a, b = await asyncio.gather(run_all(args.a, cases, args.runs, args.concurrency, "a"), run_all(args.b, cases, args.runs, args.concurrency, "b"))
    result = {"started_at": started.isoformat(timespec="seconds"), "commit": git("rev-parse", "--short", "HEAD"), "uncommitted_changes": changed(),
              "settings": settings, "cases": len(cases), "runs_per_case": args.runs, "summary": {"a": summarise(a)["overall"], "b": summarise(b)["overall"]},
              "seconds": {"a": summarise(a)["seconds"], "b": summarise(b)["seconds"]}, "decision": decide(a, b, cases)}
    path = HERE / "results" / f"{started:%Y%m%dT%H%M%SZ}-compare-{args.label}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(result | {"records": {"a": a, "b": b}}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    print("saved:", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
