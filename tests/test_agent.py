"""Agent evaluation against the REAL model (Ollama), the REAL MCP server and PostgreSQL.

Each case runs as a fresh test account (unique @studyqa.test email, deleted afterwards).
Metrics are written to reports/agent_eval_results.json. Skipped (not faked) when the model
or Ollama is not available.
"""
from __future__ import annotations

import asyncio
import json
import selectors
import time
import uuid
from pathlib import Path

import psycopg
import pytest

from conftest import TEST_DOMAIN, cleanup_test_accounts, requires_db

pytestmark = [requires_db, pytest.mark.llm]
ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((Path(__file__).with_name("agent_eval_cases.json")).read_text(encoding="utf-8"))["cases"]
REPORT = ROOT / "reports" / "agent_eval_results.json"


# ------------------------------------------------------------------ matching helpers
def _match(expected, actual) -> bool:
    if isinstance(expected, dict) and "any_of" in expected:
        return any(_match(e, actual) for e in expected["any_of"])
    if isinstance(expected, dict) and "contains" in expected:
        return actual is not None and expected["contains"].lower() in str(actual).lower()
    if isinstance(expected, list):
        return isinstance(actual, list) and len(expected) == len(actual) and all(_match(e, a) for e, a in zip(expected, actual))
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return abs(expected - actual) < 1e-6
    return actual is not None and str(expected).strip().lower() == str(actual).strip().lower()


def _subst(obj, ids):
    if isinstance(obj, str) and obj in ("{P1}", "{P2}"):
        return ids[0] if obj == "{P1}" else ids[1]
    if isinstance(obj, str):
        return obj.replace("{P1}", str(ids[0])).replace("{P2}", str(ids[1]))
    if isinstance(obj, list):
        return [_subst(x, ids) for x in obj]
    if isinstance(obj, dict):
        return {k: _subst(v, ids) for k, v in obj.items()}
    return obj


def _asks_question(text: str) -> bool:
    return text.strip().endswith(("?", "؟"))


# ------------------------------------------------------------------ runner
async def _run_all() -> list[dict]:
    from ai_agent.agent import StudyQAAgent
    from backend.services import auth_service, conversation_service as conv, student_service

    agent = StudyQAAgent()
    await agent.start()
    try:
        status = await agent.status()
        if not status["ready"]:
            return [{"skip": f"agent not ready: llm={status['llm']} startup_error={status['startup_error']}"}]
        with psycopg.connect(__import__("mcp_server.config", fromlist=["x"]).get_settings().database_url) as c:
            ids = [r[0] for r in c.execute(
                "SELECT program_id FROM programs WHERE requirements_text IS NOT NULL ORDER BY program_id LIMIT 2")]
        results = []
        for case in CASES:
            case = _subst(case, ids)
            email = f"eval-{uuid.uuid4().hex[:10]}@{TEST_DOMAIN}"
            try:
                user, _ = await asyncio.to_thread(auth_service.register, "Eval Student", email, "eval-pass-123")
                if case.get("setup_profile"):
                    await asyncio.to_thread(student_service.update_profile, user.student_id, case["setup_profile"])
                c = await asyncio.to_thread(conv.create, user.user_id)
                final, started = None, time.perf_counter()
                for text in case["turns"]:
                    async for ev in agent.run_turn(user_id=user.user_id, student_id=user.student_id,
                                                   conversation_id=c["conversation_id"], text=text):
                        if ev["type"] == "final":
                            final = ev
                profile = await asyncio.to_thread(student_service.get_profile, user.student_id)
                results.append(_score(case, final, profile, time.perf_counter() - started))
            finally:
                await asyncio.to_thread(cleanup_test_accounts, [email])
        return results
    finally:
        await agent.stop()


def _score(case: dict, final: dict, profile: dict, seconds: float) -> dict:
    tools = final.get("tools") or []
    called = [t["name"] for t in tools]
    r = {"id": case["id"], "lang": case["lang"], "category": case["category"], "called": called,
         "arguments": {t["name"]: t.get("arguments") for t in tools}, "seconds": round(seconds, 1),
         "error": final.get("error"), "answer": (final.get("content") or "")[:400], "checks": {}}
    ch = r["checks"]
    if case.get("no_tools"):
        ch["tool_selection"] = not called
    else:
        ch["tool_selection"] = all(n in called for n in case.get("tools_required", [])) and \
            not any(n in called for n in case.get("tools_forbidden", []))
    if case.get("args"):
        ok = True
        for tool, exp in case["args"].items():
            first = next((t.get("arguments") or {} for t in tools if t["name"] == tool), None)
            ok &= first is not None and all(_match(v, first.get(k)) for k, v in exp.items())
        ch["argument_accuracy"] = ok
    if case.get("profile_after"):
        ch["extraction"] = all(_match(v, profile.get(k)) for k, v in case["profile_after"].items())
    if case.get("unrestricted_after"):
        ch["unrestricted"] = all(k in (profile.get("unrestricted_preferences") or []) for k in case["unrestricted_after"])
    if case.get("multi_step"):
        ch["multi_step"] = ch["tool_selection"] and ch.get("argument_accuracy", True) and ch.get("extraction", True)
    if case.get("no_clarification"):
        ch["no_unnecessary_clarification"] = bool(called) or not _asks_question(final.get("content") or "")
    ch["tools_succeeded"] = all(t.get("ok") for t in tools) if tools else True
    ch["answered"] = bool((final.get("content") or "").strip()) and not final.get("error")
    r["passed"] = all(ch.values())
    return r


def _metrics(results: list[dict]) -> dict:
    def rate(key):
        vals = [r["checks"][key] for r in results if key in r["checks"]]
        return {"passed": sum(vals), "total": len(vals), "rate": round(sum(vals) / len(vals), 3) if vals else None}
    clar = rate("no_unnecessary_clarification")
    return {
        "cases": len(results), "cases_passed": sum(r["passed"] for r in results),
        "tool_selection_accuracy": rate("tool_selection"), "argument_accuracy": rate("argument_accuracy"),
        "extraction_accuracy": rate("extraction"), "multi_step_success": rate("multi_step"),
        "unrestricted_preference_handling": rate("unrestricted"),
        "unnecessary_clarification_rate": round(1 - clar["rate"], 3) if clar["rate"] is not None else None,
        "tool_execution_success": rate("tools_succeeded"),
        "avg_seconds_per_case": round(sum(r["seconds"] for r in results) / len(results), 1),
    }


@pytest.fixture(scope="module")
def eval_results():
    results = asyncio.run(_run_all(), loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()))
    if results and "skip" in results[0]:
        pytest.skip(results[0]["skip"])
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(json.dumps({"metrics": _metrics(results), "results": results}, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    return results


def test_case_count():
    assert len(CASES) >= 25


def test_agent_eval_metrics(eval_results):
    m = _metrics(eval_results)
    print(json.dumps(m, indent=2))
    failed = [(r["id"], {k: v for k, v in r["checks"].items() if not v}) for r in eval_results if not r["passed"]]
    print("failed cases:", json.dumps(failed, ensure_ascii=False))
    # Thresholds for a 4B local model; exact numbers are in reports/agent_eval_results.json.
    assert m["tool_selection_accuracy"]["rate"] >= 0.8
    assert m["argument_accuracy"]["rate"] >= 0.7
    assert m["tool_execution_success"]["rate"] >= 0.9
