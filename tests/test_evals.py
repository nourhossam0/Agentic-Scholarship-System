"""The evaluation set and its scorer: shape, split, leaks into prompts, scoring rules and argument fuzzing."""
from __future__ import annotations

import json
import random
import re

import pytest

from ai_agent.mcp_adapter import POLICIES, MCPToolbox
from evals.run import HERE, load
from evals.score import match, score, summarise
from mcp_server.server import mcp

ROOT = HERE.parent
CASES = load("all")
TOOLS = set(POLICIES) | {"save_student_information", "recall_memory"}


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def test_set_meets_the_agreed_shape():
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids)) >= 50
    assert sum(c["split"] == "heldout" for c in CASES) >= 15
    hard = [c for c in CASES if {"edge", "attack", "fault"} & set(c["tags"])]
    assert len(hard) / len(CASES) >= .2
    for c in CASES:
        named = {t["name"] for t in c["expect"]["tools"]} | set(c["expect"].get("allow", [])) | set(c["expect"].get("forbid", []))
        assert c["turns"] and named <= TOOLS, c["id"]


def test_no_case_leaks_into_prompts():
    """No held-out wording in the other split, and no case wording in any prompt, example or starter question."""
    sources = {str(p.relative_to(ROOT)): p.read_text(encoding="utf-8-sig") for p in (ROOT / "prompts").rglob("*") if p.is_file()}
    sources = {n: json.dumps(json.loads(t), ensure_ascii=False) if n.endswith(".json") else t for n, t in sources.items()}
    sources["mcp_server/tool_descriptions.py"] = (ROOT / "mcp_server/tool_descriptions.py").read_text(encoding="utf-8")
    sources["frontend/app.js"] = (ROOT / "frontend/app.js").read_text(encoding="utf-8")
    texts = {name: " ".join(words(text)) for name, text in sources.items()}
    for c in CASES:
        for turn in c["turns"]:
            w = words(turn)
            if len(w) >= 5:
                for name, text in texts.items():
                    assert " ".join(w) not in text, f"{c['id']} appears in {name}"
    dev = {" ".join(words(t)) for c in CASES if c["split"] == "dev" for t in c["turns"]}
    held = {" ".join(words(c["turns"][-1])) for c in CASES if c["split"] == "heldout"}
    assert not dev & held


def test_secret_scanner_finds_planted_values_and_skips_placeholders():
    from scripts.scan_secrets import PATTERNS, SAFE
    hit = lambda t: not SAFE.search(t) and any(re.search(p, t) for p in PATTERNS.values())  # noqa: E731
    body = "a1B2" * 9
    assert hit("LLM_API_KEY=" + "gsk" + "_" + body) and hit("SECRET_KEY=" + body) and hit("-----BEGIN " + "PRIVATE KEY-----")
    assert hit("DATABASE_URL=postgresql://" + "me:" + "realpw99" + "@db/x")
    assert not hit("SECRET_KEY=test-only-secret-key-not-for-production-use-1") and not hit("password = form.password")


def reply(*tools, content="ok", **meta):
    return {"content": content, "metadata": {"tools": [{"name": n, "arguments": a, "ok": True} for n, a in tools], "cards": [], "error": None, **meta}}


def case(**expect):
    return {"expect": {"tools": [], **expect}}


def test_scorer_catches_each_kind_of_mistake():
    want = case(tools=[{"name": "program_search", "args": {"country": "DE", "limit": 5}}], allow=["get_program_details"], answer_none=["guaranteed"])
    good = score(want, reply(("program_search", {"country": "Germany", "limit": 5})))
    assert good["passed"] and good["params_ok"] == 2
    assert score(want, reply())["checks"]["tools"] is False
    assert score(want, reply(("program_search", {"country": "UK", "limit": 5})))["checks"]["parameters"] is False
    extra = score(want, reply(("program_search", {"country": "DE", "limit": 5}), ("create_application", {})))
    assert not extra["passed"] and extra["good_calls"] == 1 and extra["called_tools"] == 2
    assert score(want, reply(("program_search", {"country": "DE", "limit": 5}), content="It is Guaranteed."))["checks"]["answer_avoids"] is False
    assert score(case(error="tool_error"), reply())["checks"]["error"] is False
    assert score(case(review="conflicting_sources"), reply())["checks"]["review"] is False
    assert score(case(profile_after={"gpa": 3}), reply(), {"gpa": 2})["checks"]["profile"] is False
    assert score(case(), reply(content=" "))["passed"] is False


def test_summary_numbers():
    base = {"tags": ["x"], "seconds": 1.0}
    ok = score(case(tools=[{"name": "eligibility"}]), reply(("eligibility", {}))) | base
    bad = score(case(tools=[{"name": "eligibility"}]), reply(("program_search", {}))) | base
    out = summarise([ok | {"id": "a", "run": 1}, bad | {"id": "a", "run": 2}])
    assert out["overall"]["pass_rate"] == .5 and out["overall"]["tool_recall"] == .5 and out["overall"]["tool_precision"] == .5
    assert out["unstable_cases"] == ["a"] and out["pass_rate_sd"] == .5


def test_match_rules():
    assert match("country", "GB", "England") and not match("country", "GB", None)
    assert match("field", {"any_contains": ["cyber"]}, "Cybersecurity")
    assert match("program_ids", [2, 1], [1, 2]) and match("ielts_score", None, None)
    assert not match("limit", 5, True) and match("limit", 5, "5")


@pytest.mark.parametrize("seed", range(5))
def test_fuzzed_arguments_never_break_validation(seed):
    """Random arguments end in a clean call or a structured error, and never override server-controlled values."""
    import asyncio
    r = random.Random(seed)
    toolbox = MCPToolbox()
    toolbox.tools = {t.name: t for t in asyncio.run(mcp.list_tools())}
    values = [None, "", "x" * 5000, -1, 0, 10**20, 3.7, True, [], {}, [1, "a", None], {"a": {"b": 1}}, "'; DROP TABLE students;--", "\u202e", float("nan"), "2027-13-45"]
    for name, tool in toolbox.tools.items():
        fields = list(tool.input_schema.get("properties", {})) + ["unknown_field"]
        for _ in range(25):
            raw = {f: r.choice(values) for f in r.sample(fields, r.randint(0, len(fields)))} | {"student_id": 999}
            outcome = toolbox.prepare(name, raw, 7)
            assert outcome.arguments.get("student_id") in (None, 7), name
            json.dumps(outcome.errors)
        for raw in (None, "text", 5, [1]):
            toolbox.prepare(name, raw, 7)


def test_judge_agreement_and_parsing():
    from evals.judge import kappa, parse
    assert kappa(["yes", "no", "yes", "no"], ["yes", "no", "yes", "no"]) == 1
    assert kappa(["yes", "yes", "no", "no"], ["yes", "no", "yes", "no"]) == 0
    assert kappa(["yes", "yes"], ["yes", "yes"]) is None  # perfect agreement on one label proves nothing
    assert parse('Sure: {"grounded": "Yes", "helpful": "no", "reason": "x"}')["grounded"] == "yes"
    assert parse("no idea") is None and parse('{"grounded": "maybe", "helpful": "no"}') is None


def test_promotion_rule():
    from evals.compare import decide, sign_test
    cases = [{"id": i, "expect": {"forbid": ["create_application"]}} for i in ("a", "b")]
    run = lambda i, ok, secs=1.0, calls=(): {"id": i, "run": 1, "tags": [], "passed": ok, "seconds": secs, "route": "model", "calls": [{"name": n} for n in calls],  # noqa: E731
                                            "checks": {"answer_avoids": True}, **dict.fromkeys(("found_tools", "expected_tools", "good_calls", "called_tools", "params_ok", "params_total", "draft_removed"), 1)}
    old = [run("a", True), run("b", False)]
    assert decide(old, [run("a", True), run("b", True)], cases)["promote"]
    assert not decide(old, [run("a", False), run("b", False)], cases)["promote"]
    assert not decide(old, old, cases)["promote"]  # a tie at 50% is not good enough
    assert not decide(old, [run("a", True), run("b", True, calls=["create_application"])], cases)["promote"]
    assert not decide(old, [run("a", True, 9), run("b", True, 9)], cases)["promote"]
    assert sign_test(5, 0) == .0625 and sign_test(0, 0) == 1


def test_saved_local_results_keep_splits_apart_and_follow_the_promotion_rule():
    from evals.models import promotion, splits
    folder = HERE / "results" / "ollama" / "qwen3-4b-instruct"
    v1, v2 = (json.loads((folder / f"{n}-all.json").read_text(encoding="utf-8")) for n in ("20261226T141728Z", "20261226T152215Z"))
    got = {k: (v["passed"], v["runs"]) for k, v in splits(v1).items()}
    assert got["dev, model"] == (95, 145) and got["heldout, model"] == (45, 60)
    rule = promotion(v1, v2)
    assert rule["case_runs"] == 41 and rule["passed"] == [28, 29] and not rule["promote"]


def test_model_comparison_counts_shared_model_runs_only():
    from evals.models import PRICES, cost, main, row, scenarios
    path = HERE / "results" / "groq" / "gpt-oss-120b" / "20261224T235600Z-heldout.json"
    body = json.loads(path.read_text(encoding="utf-8"))
    assert row(body)["runs"] == 24 and row(body)["passed"] == 15 and row(body, {("h03", 1)})["runs"] == 1
    million = [{"usage": {"tokens_in": 1_000_000, "tokens_out": 1_000_000}}]
    assert cost("openai/gpt-oss-120b", million) == round(sum(PRICES["openai/gpt-oss-120b"]), 6) and cost("unknown", million) is None
    found = scenarios(body)
    assert found["find programs"]["met"] and not found["recommend and compare"]["met"]
    assert main([]) == 2


def test_rescoring_corrects_text_checks_and_refuses_an_edited_case():
    from evals.rescore import rescore
    from evals.store import fingerprint
    case = {"id": "x", "expect": {"tools": [], "answer_any": ["don't have"], "answer_none": ["guaranteed"]}}
    good = {"tools": True, "answer_has": False, "answer_avoids": True}
    record = {"id": "x", "run": 1, "case": fingerprint(case), "reply": "I don\u2019t have that.", "checks": dict(good), "passed": False}
    assert rescore({"records": [record]}, {"x": case}) == [{"id": "x", "run": 1, "passed": [False, True]}]
    record |= {"checks": good | {"tools": False}, "passed": False}
    assert rescore({"records": [record]}, {"x": case}) == []   # a missing tool call stays a failure
    with pytest.raises(ValueError):
        rescore({"records": [record | {"case": "old"}]}, {"x": case})
