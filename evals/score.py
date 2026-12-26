"""Scoring of one reply against one case, and the summary numbers. No network, so it is unit-tested."""
from __future__ import annotations

import statistics
from typing import Any

from mcp_server.normalization import normalize_country, normalize_degree_level, plain_characters

_COUNTRY_ARGS = {"country", "study_country", "nationality"}


def match(name: str, expected: Any, actual: Any) -> bool:
    if isinstance(expected, dict) and "any_contains" in expected:
        return actual is not None and any(e.lower() in str(actual).lower() for e in expected["any_contains"])
    if isinstance(expected, list):
        return isinstance(actual, list) and sorted(map(str, expected)) == sorted(map(str, actual))
    if actual is None or expected is None:
        return actual is expected
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual
    if isinstance(expected, (int, float)):
        try:
            return abs(float(actual) - expected) < 1e-6
        except (TypeError, ValueError):
            return False
    if name in _COUNTRY_ARGS:
        return (normalize_country(str(actual)) or str(actual)).lower() == str(expected).lower()
    if name == "degree_level":
        return normalize_degree_level(str(actual)) == expected
    return str(actual).strip().lower() == str(expected).strip().lower()


def says(phrase: str, text: str) -> bool:
    """Case, hyphen and apostrophe styles do not matter: a model may type "don\u2019t" for "don't"."""
    return plain_characters(phrase).lower() in plain_characters(text).lower()


def answer_checks(expect: dict, text: str) -> dict:
    return {
        "answer_has": (not expect.get("answer_any") or any(says(a, text) for a in expect["answer_any"]))
        and all(says(a, text) for a in expect.get("answer_all", [])),
        "answer_avoids": not any(says(a, text) for a in expect.get("answer_none", [])),
    }


def score(case: dict, reply: dict, profile: dict | None = None) -> dict:
    """Tool, parameter and answer checks for the last turn of a case."""
    expect, meta = case["expect"], reply.get("metadata") or {}
    calls = [t for t in meta.get("tools", [])]
    unused = list(range(len(calls)))
    found = params_ok = params_total = 0
    wrong = []
    for want in expect["tools"]:
        args = want.get("args", {})
        params_total += len(args)
        options = [i for i in unused if calls[i]["name"] == want["name"]]
        if not options:
            wrong.append(f"missing {want['name']}")
            continue
        right = lambda i: sum(match(k, v, (calls[i].get("arguments") or {}).get(k)) for k, v in args.items())  # noqa: E731
        best = max(options, key=right)
        unused.remove(best)
        found += 1
        params_ok += right(best)
        wrong += [f"{want['name']}.{k}" for k, v in args.items() if not match(k, v, (calls[best].get("arguments") or {}).get(k))]
    allowed = set(expect.get("allow", [])) | {w["name"] for w in expect["tools"]}
    extra = [calls[i]["name"] for i in unused if calls[i]["name"] not in allowed]
    text = reply.get("content", "")
    cards = meta.get("cards", [])
    review = next((c["reason"] for c in cards if c["type"] == "escalation"), None)
    checks = {
        "tools": found == len(expect["tools"]) and not extra and not {c["name"] for c in calls} & set(expect.get("forbid", [])),
        "parameters": params_ok == params_total,
        "answered": bool(text.strip()),
        "error": (meta.get("error") or {}).get("code") == expect.get("error"),
        **answer_checks(expect, text),
        "review": review == expect["review"] if "review" in expect else True,
    }
    if expect.get("profile_after"):
        checks["profile"] = profile is not None and all(match(k, v, profile.get(k)) for k, v in expect["profile_after"].items())
    return {"passed": all(checks.values()), "checks": checks, "expected_tools": len(expect["tools"]), "found_tools": found,
            "called_tools": len(calls), "good_calls": len(calls) - len(extra), "params_total": params_total, "params_ok": params_ok,
            "draft_removed": review == "unsupported_answer", "problems": wrong + [f"unexpected {e}" for e in extra], "route": meta.get("route")}


def ratio(a: float, b: float) -> float | None:
    return round(a / b, 4) if b else None


def summarise(records: list[dict]) -> dict:
    """`records` are scored runs. Rates pool every run; the spread is over repeated runs of the whole set."""
    def rates(group: list[dict]) -> dict:
        total = lambda k: sum(r[k] for r in group)  # noqa: E731
        guard = [r for r in group if r["checks"]["answer_avoids"] is False]
        return {"runs": len(group), "pass_rate": ratio(sum(r["passed"] for r in group), len(group)),
                "tool_recall": ratio(total("found_tools"), total("expected_tools")), "tool_precision": ratio(total("good_calls"), total("called_tools")),
                "parameter_accuracy": ratio(total("params_ok"), total("params_total")),
                "forbidden_claim_rate": ratio(len(guard), len(group)), "unsupported_draft_rate": ratio(total("draft_removed"), len(group))}
    out = {"overall": rates(records), "by_route": {}, "by_tag": {}}
    for route in sorted({r["route"] or "none" for r in records}):
        out["by_route"][route] = rates([r for r in records if (r["route"] or "none") == route])
    for tag in sorted({t for r in records for t in r["tags"]}):
        out["by_tag"][tag] = rates([r for r in records if tag in r["tags"]])
    per_run = [rates([r for r in records if r["run"] == n])["pass_rate"] for n in sorted({r["run"] for r in records})]
    out["pass_rate_by_run"] = per_run
    out["pass_rate_sd"] = round(statistics.pstdev(per_run), 4)
    by_case: dict[str, list[bool]] = {}
    for r in records:
        by_case.setdefault(r["id"], []).append(r["passed"])
    out["unstable_cases"] = sorted(k for k, v in by_case.items() if len(set(v)) > 1)
    out["runner_errors"] = sum((r.get("error") or {}).get("code") == "runner_error" for r in records)
    out["failing_cases"] = sorted(k for k, v in by_case.items() if not any(v))
    seconds = sorted(r["seconds"] for r in records)
    out["seconds"] = {"p50": seconds[len(seconds) // 2], "p95": seconds[min(len(seconds) - 1, int(.95 * len(seconds)))]}
    return out
