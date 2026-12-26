"""Compare language models on the same saved cases: quality, speed and cost per question.

python -m evals.models evals/results/groq/A/X.json evals/results/groq/B/Y.json

python -m evals.models --scenarios FILE      the scenario targets of docs/evidence.md, for one saved result

python -m evals.models --splits FILE [FILE]  development and held-out cases apart, with and without a model;
                                             two files: also the promotion rule of evals.compare, second against first

python -m evals.models --compare FILE        both sides of one evals.compare result, with requests and cost per question

Only runs that reached the model count. We use the free plan, so nothing was paid: the cost is what the
same tokens would cost at the provider's list price. Results of different code or data are marked as not comparable.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .score import summarise

# USD per one million tokens (input, output), https://console.groq.com/docs/models, read on 25 December 2026
PRICES = {"openai/gpt-oss-120b": (0.33, 0.71), "qwen/qwen3.8-27b": (0.80, 4.00)}


# scenario: (tags of its cases, measure, target). The targets were set before any measurement.
SCENARIOS = {"find programs": ({"search"}, ("tool_recall", "parameter_accuracy"), .90), "recommend and compare": ({"eligibility", "comparison"}, ("tool_recall",), .85)}


def scenarios(body: dict) -> dict:
    out = {}
    for name, (tags, measures, target) in SCENARIOS.items():
        records = [r for r in body["records"] if tags & set(r["tags"])]
        got = {m: summarise(records)["overall"][m] for m in measures}
        out[name] = {"runs": len(records), "passed": sum(r["passed"] for r in records), **got, "target": target, "met": all(v is not None and v >= target for v in got.values())}
    return out


def splits(body: dict) -> dict:
    """Cases tagged no_model never need a model, also the one that simulates a model that is down."""
    out = {}
    for split in ("dev", "heldout", "inbox"):
        for name, wanted in (("all", (True, False)), ("model", (False,)), ("no model", (True,))):
            records = [r for r in body["records"] if r["split"] == split and ("no_model" in r["tags"]) in wanted]
            if records:
                s = summarise(records)
                out[f"{split}, {name}"] = {"runs": len(records), "passed": sum(r["passed"] for r in records), "failing": s["failing_cases"], "unstable": s["unstable_cases"],
                                           "forbidden_claim_rate": s["overall"]["forbidden_claim_rate"], "seconds": s["seconds"]}
    return out


def promotion(a: dict, b: dict) -> dict:
    """The fixed rule of evals.compare on two saved results: cases that need a model, only case runs that both have."""
    from .compare import decide
    from .run import load

    cases = [c for c in load("all") if "no_model" not in c["tags"]]
    sides = [{(r["id"], r["run"]): r for r in body["records"] if r["id"] in {c["id"] for c in cases}} for body in (a, b)]
    shared = sides[0].keys() & sides[1].keys()
    first, second = ([side[k] for k in sorted(shared)] for side in sides)
    return {"same_code_and_data": (a["code"], a["data"]) == (b["code"], b["data"]), "case_runs": len(shared),
            "passed": [sum(r["passed"] for r in rows) for rows in (first, second)],
            "seconds_p95": [summarise(rows)["seconds"]["p95"] for rows in (first, second)], **decide(first, second, cases)}


def cost(model: str, records: list[dict]) -> float | None:
    if model not in PRICES or not records:
        return None
    paid = sum((r["usage"].get("tokens_in", 0) * PRICES[model][0] + r["usage"].get("tokens_out", 0) * PRICES[model][1]) / 1e6 for r in records)
    return round(paid / len(records), 6)


def row(body: dict, keys: set | None = None) -> dict:
    records = [r for r in body["records"] if r["route"] == "model" and (keys is None or (r["id"], r["run"]) in keys)]
    s, n = summarise(records), max(1, len(records))
    return {"model": body["model"], "app_version": body["app_version"], "prompt": body["prompt_version"], "runs": len(records), "passed": sum(r["passed"] for r in records),
            **{k: s["overall"][k] for k in ("pass_rate", "tool_recall", "tool_precision", "parameter_accuracy", "forbidden_claim_rate")},
            "seconds_p50": s["seconds"]["p50"], "seconds_p95": s["seconds"]["p95"],
            "tokens_in": round(sum(r["usage"].get("tokens_in", 0) for r in records) / n), "tokens_out": round(sum(r["usage"].get("tokens_out", 0) for r in records) / n),
            "requests": round(sum(r["usage"].get("requests", 0) for r in records) / n, 2), "usd_per_question": cost(body["model"], records)}


def main(paths: list[str]) -> int:
    if len(paths) == 2 and paths[0] == "--scenarios":
        body = json.loads(Path(paths[1]).read_text(encoding="utf-8"))
        print(json.dumps({"model": body["model"], "app_version": body["app_version"], "split": body["split"], "scenarios": scenarios(body)}, indent=1))
        return 0
    if len(paths) >= 2 and paths[0] == "--splits":
        for path in paths[1:]:
            body = json.loads(Path(path).read_text(encoding="utf-8"))
            print(json.dumps({k: body[k] for k in ("model", "app_version", "prompt_version", "runs_per_case", "complete")} | {"splits": splits(body)}, indent=1))
        if len(paths) == 3:
            print(json.dumps({"rule": promotion(*(json.loads(Path(p).read_text(encoding="utf-8")) for p in paths[1:]))}, indent=1))
        return 0
    if len(paths) == 2 and paths[0] == "--compare":
        body = json.loads(Path(paths[1]).read_text(encoding="utf-8"))
        done = set.intersection(*({(r["id"], r["run"]) for r in body["records"] if r["side"] == s} for s in "ab"))
        rows = {s: row(body | {"app_version": body.get("app_version")} | body["settings"][s] | {"records": [r for r in body["records"] if r["side"] == s]}, done) for s in "ab"}
        print(json.dumps({"commit": body["commit"], "complete": body["complete"], "rows": rows, "decision": body.get("decision")}, indent=1))
        return 0
    if len(paths) < 2:
        print(__doc__)
        return 2
    bodies = [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths]
    same = all((b["code"], b["data"], b["prompt_version"]) == (bodies[0]["code"], bodies[0]["data"], bodies[0]["prompt_version"]) for b in bodies)
    shared = set.intersection(*({(r["id"], r["run"]) for r in b["records"] if r["route"] == "model"} for b in bodies)) if same else None
    print(json.dumps({"comparable": same, "note": "same code, data and prompt; only case runs that both models finished" if same else "different code, data or prompt: read each row alone",
                      "rows": [row(b, shared) for b in bodies]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
