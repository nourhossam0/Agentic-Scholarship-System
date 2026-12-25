"""Shadow run and paired A/B test: send the same requests to two copies of the app and compare them.

python -m evals.compare --a http://localhost:8000 --b http://localhost:8001 --runs 5
python -m evals.compare --no-model --label release      a new release of the app, without using the free limit

A is what students use now, B is the candidate. Students never see B's replies, and B writes only to
its own synthetic accounts. The rule for promoting B is fixed here, before any result is known:
  1. B passes at least as many case runs as A;
  2. B makes no new forbidden claim or forbidden tool call;
  3. B's p95 time is at most 1.25 times A's;
  4. B passes at least 80% of case runs, so a tie between two bad versions changes nothing.
It pauses at the free limit; --resume continues. Only cases finished on both sides are compared.
The p-value is an exact sign test over cases (each case counts once), so repeats do not inflate it.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math

from .run import changed, commit, get_health, jobs_for, load
from .score import summarise
from .store import SAME, Store, work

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
    p.add_argument("--resume", action="store_true")
    p.add_argument("--label", default="shadow")
    p.add_argument("--no-model", action="store_true", help="compare two versions of the app on the cases that never reach a language model")
    args = p.parse_args()
    # For a new prompt or model, cases that never reach the model are identical and would only hide a difference.
    # For a new release of the app (--no-model) they are the ones that can break.
    cases = [c for c in load(args.split) if ("no_model" in c["tags"]) == args.no_model and (args.no_model or not c.get("fault")) and (not args.only or c["id"] in args.only.split(","))]
    settings = {}
    for side, url in (("a", args.a), ("b", args.b)):
        health = await get_health(url)
        if not args.no_model and not health["llm"].get("model"):
            print(f"The model of {side.upper()} ({url}) is not reachable.")
            return 2
        settings[side] = {k: health.get(k) for k in SAME}
    if settings["a"] == settings["b"]:
        print("A and B have the same settings; there is nothing to compare.")
        return 2
    a_settings = settings["a"]
    store = Store(f"compare-{args.label}", {"commit": commit(), "uncommitted_changes": changed(), "settings": settings}, a_settings, resume=args.resume)
    if store.body["settings"] != settings:
        store = Store(f"compare-{args.label}", {"commit": commit(), "uncommitted_changes": changed(), "settings": settings}, a_settings)
    # A and B take turns case by case, so a pause or a slow hour affects both.
    order = {(c["id"], n): i for i, (n, c) in enumerate((n, c) for n in range(1, args.runs + 1) for c in cases)}
    jobs = []
    for n in range(1, args.runs + 1):
        for c in cases:
            for side, url in (("a", args.a), ("b", args.b)):
                jobs += jobs_for(url, [c], 1, store, first=n, side=side)
    paused = await work(jobs, 1)
    ids = {c["id"] for c in cases}
    sides = {s: {(r["id"], r["run"]): r for r in store.records if r["side"] == s and r["id"] in ids} for s in "ab"}
    both = sorted(sides["a"].keys() & sides["b"].keys(), key=lambda k: order.get(k, 0))
    if not both:
        print("PAUSED before both sides finished a case.", paused)
        return 0
    a, b = [sides["a"][k] for k in both], [sides["b"][k] for k in both]
    done = [c for c in cases if c["id"] in {k[0] for k in both}]
    result = {"settings": settings, "cases": len(done), "runs_per_case": args.runs, "compared_runs": len(both), "complete": paused is None,
              "summary": {"a": summarise(a)["overall"], "b": summarise(b)["overall"]}, "seconds": {"a": summarise(a)["seconds"], "b": summarise(b)["seconds"]},
              "decision": decide(a, b, done)}
    if paused:   # half a comparison never changes what students use
        result["decision"]["promote"] = False
    store.save(**result)
    print(json.dumps(result, ensure_ascii=False, indent=1))
    print("saved:", store.path)
    if paused:
        print("PAUSED.", paused)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
