"""The free limit: every attempt is counted, tests stop at 75 of 100, the reserve stays, and no finished case is paid for twice."""
from __future__ import annotations

import asyncio
import json
import time

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from ai_agent import quota
from ai_agent.config import AgentSettings
from ai_agent.llm import build_llm
from evals import judge, run
from evals.store import Store, fingerprint, version_of, work
from fake_model import FakeModel
from test_agent_inference import ScriptedModel, make_agent, toolbox  # noqa: F401


@pytest.fixture
def log(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_USAGE_FILE", str(tmp_path / "usage.jsonl"))
    for name, value in {"LLM_DAILY_REQUESTS": "100", "LLM_TOKENS_PER_MINUTE": "0", "LLM_RESERVE_SHARE": "0.25", "LLM_DAILY_TOKENS": "0"}.items():
        monkeypatch.setenv(name, value)
    return tmp_path / "usage.jsonl"


@pytest.fixture
def fake():
    server = FakeModel()
    yield server
    server.close()


def ask(model, purpose="test", usage=None):
    async def go():
        end = time.monotonic() + 20
        return await quota.call(lambda: model.ainvoke([HumanMessage("private words")]), where="local", model="fake", purpose=purpose,
                                expected_tokens=10, time_left=lambda: end - time.monotonic(), usage={} if usage is None else usage)
    return asyncio.run(go())


def real_client(fake):
    return build_llm(AgentSettings(llm_api_key="secret-key", llm_base_url=fake.url, llm_model="fake"))


def test_tests_pause_at_75_and_the_reserve_of_25_stays_for_people(log, fake):
    model = real_client(fake)
    for _ in range(75):
        ask(model)
    with pytest.raises(quota.QuotaPaused):
        ask(model)
    assert fake.requests == 75   # the refused one was never sent
    state = quota.state("local", "fake")
    assert (state["requests_used"], state["left_for_tests"], state["left_in_total"]) == (75, 0, 25) and state["next_test_request_in_s"] > 0
    for _ in range(25):
        ask(model, "manual")
    with pytest.raises(quota.RateLimited):
        ask(model, "manual")
    assert fake.requests == 100
    assert "private words" not in log.read_text() and "secret-key" not in log.read_text()


def test_retries_and_failures_are_counted_exactly_once(log, fake):
    model, usage = real_client(fake), {}
    fake.answers = [429, 200, 500, 500, 400]
    ask(model, usage=usage)
    assert usage["requests"] == 2 and usage["tokens_in"] == 10
    for _ in range(2):
        with pytest.raises(Exception):  # noqa: B017 - two 500s, then a 400 that is not repeated
            ask(model)
    rows = quota.entries()
    assert len(rows) == fake.requests == 5
    assert [(r["ok"], r["retry"]) for r in rows] == [(False, False), (True, True), (False, False), (False, True), (False, False)]


def test_the_lower_of_both_counts_is_trusted(log, fake):
    fake.remaining = 41   # the same key was used elsewhere
    ask(real_client(fake))
    state = quota.state("local", "fake")
    assert 58 <= state["requests_used"] <= 60 and state["left_for_tests"] <= 17


def test_parallel_requests_cannot_overrun_the_test_share(log, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_REQUESTS", "4")
    sent = 0

    async def send():
        nonlocal sent
        sent += 1
        await asyncio.sleep(.05)
        return AIMessage("ok")

    async def go():
        return await asyncio.gather(*(quota.call(send, where="g", model="m", purpose="test", expected_tokens=1, time_left=lambda: 9, usage={})
                                      for _ in range(8)), return_exceptions=True)
    results = asyncio.run(go())
    assert sent == 3 and sum(isinstance(r, quota.QuotaPaused) for r in results) == 5


def test_no_budget_for_tests_on_the_demo_day(log, monkeypatch):
    monkeypatch.setenv("LLM_RESERVE_SHARE", "1")
    state = quota.state("g", "m")
    assert state["left_for_tests"] == 0 and state["left_in_total"] == 100


def test_minute_limit_waits_only_as_long_as_needed(log, monkeypatch):
    monkeypatch.setenv("LLM_TOKENS_PER_MINUTE", "8000")
    now = time.time()
    log.write_text("".join(json.dumps({"at": now - age, "provider": "g", "model": "m", "purpose": "test", "ok": True, "retry": False,
                                       "tokens_in": 4000, "tokens_out": 0, "remaining": None}) + "\n" for age in (50, 20)))
    assert 8 < quota._pause_needed("g", "m", 4000) < 11
    assert quota._pause_needed("g", "m", 0) == 0 and quota._pause_needed("g", "other", 8000) == 0


def test_agent_reports_the_pause_and_counts_local_use(log, monkeypatch, toolbox):  # noqa: F811
    async def ask_agent(agent, purpose):
        return [e async for e in agent.run_turn(user_id=1, student_id=7, conversation_id="q", text="What should I do?", purpose=purpose)][-1]
    monkeypatch.setenv("LLM_RESERVE_SHARE", "1")
    model = ScriptedModel(AIMessage("Tell me your subject."), AIMessage("Tell me your subject."))
    hosted = make_agent(toolbox, model, llm_api_key="x", llm_model="m", llm_base_url="https://api.groq.com/openai/v1")
    paused = asyncio.run(ask_agent(hosted, "test"))
    assert paused["error"]["code"] == "quota_paused" and not model.invocations
    answered = asyncio.run(ask_agent(hosted, "manual"))
    assert answered["error"] is None and answered["usage"]["requests"] == 1
    assert quota.state("groq", "m")["requests_used"] == 1
    monkeypatch.setenv("LLM_DAILY_REQUESTS", "1")
    limited = asyncio.run(ask_agent(hosted, "manual"))
    assert limited["error"]["code"] == "rate_limited" and "Please wait a moment" in limited["content"]
    local = asyncio.run(ask_agent(make_agent(toolbox, model, llm_api_key=""), "test"))
    assert local["error"] is None and quota.entries()[-1]["provider"] == "ollama"


HEALTH = {"provider": "groq", "model": "qwen/qwen3.8-27b", "prompt_version": "v1", "guards": {}, "code": "c1", "data": "d1"}
CASES = [{"id": f"x{i}", "split": "dev", "tags": [], "profile": {}, "turns": ["q"], "expect": {"tools": []}} for i in range(4)]


def run_cases(monkeypatch, tmp_path, *, left, health=HEALTH, resume=True, cases=CASES, code=None):
    """Run the real job and storage code with a stand-in for the app; returns (cases sent, store, pause reason)."""
    sent, budget = [], {"left_for_tests": left, "next_test_request_in_s": 60, "requests_used": 75, "requests_limit": 100}

    async def run_case(app, case, number, stamp):
        sent.append(case["id"])
        budget["left_for_tests"] -= 3
        error = {"code": code.pop(0)} if code else None
        return {"id": case["id"], "run": number, "case": fingerprint(case), "passed": case["id"] != "x1", "seconds": 1, "error": error}

    async def get_health(app):
        return health | {"quota": budget}
    monkeypatch.setattr(run, "run_case", run_case)
    monkeypatch.setattr(run, "get_health", get_health)
    store = Store("dev", {}, version_of(health), resume=resume, root=tmp_path)
    return sent, store, asyncio.run(work(run.jobs_for("app", cases, 1, store), 1))


def test_run_pauses_saves_and_resumes_without_repeating_a_case(monkeypatch, tmp_path):
    sent, store, reason = run_cases(monkeypatch, tmp_path, left=7)
    assert sent == ["x0", "x1"] and "--resume" in reason   # 1 request left is not enough for a whole case
    assert store.path.parent == tmp_path / "groq" / "qwen3.8-27b"
    assert len(json.loads(store.path.read_text(encoding="utf-8"))["records"]) == 2
    sent, again, reason = run_cases(monkeypatch, tmp_path, left=99)
    assert sent == ["x2", "x3"] and reason is None and again.path == store.path   # the wrong answer x1 is kept, not repeated
    assert run_cases(monkeypatch, tmp_path, left=99)[0] == []


def test_limit_errors_are_repeated_and_never_scored(monkeypatch, tmp_path):
    sent, store, reason = run_cases(monkeypatch, tmp_path, left=99, code=["runner_error", "quota_paused"])
    assert sent == ["x0", "x1"] and reason and [r["id"] for r in store.records] == ["x0"]
    assert run_cases(monkeypatch, tmp_path, left=99)[0] == ["x0", "x1", "x2", "x3"]


@pytest.mark.parametrize("change", [{"code": "c2"}, {"data": "d2"}, {"model": "openai/gpt-oss-120b"}, {"provider": "ollama"}, {"prompt_version": "v2"}])
def test_another_version_never_reuses_results(monkeypatch, tmp_path, change):
    first = run_cases(monkeypatch, tmp_path, left=99)[1]
    sent, second, _ = run_cases(monkeypatch, tmp_path, left=99, health=HEALTH | change)
    assert len(sent) == 4 and second.path != first.path or second.path.parent != first.path.parent


def test_changed_case_is_repeated_alone(monkeypatch, tmp_path):
    run_cases(monkeypatch, tmp_path, left=99)
    assert run_cases(monkeypatch, tmp_path, left=99, cases=[CASES[0] | {"turns": ["new"]}, *CASES[1:]])[0] == ["x0"]


def test_cases_without_a_model_ignore_the_budget(monkeypatch, tmp_path):
    cases = [c | {"tags": ["no_model"]} for c in CASES]
    sent, store, reason = run_cases(monkeypatch, tmp_path, left=0, cases=cases)
    assert len(sent) == 4 and reason is None


def test_returned_results_are_checked():
    from evals.score import score, summarise
    from evals.verify import problems
    records = [{"id": c["id"], "tags": [], "run": 1, "case": fingerprint(c), "seconds": 1, "error": None} | score(c, {"content": "x"}) for c in CASES]
    body = {"code": "c1", "records": records, "summary": json.loads(json.dumps(summarise(records)))}
    assert problems(body, CASES, "c1") == []
    assert "code version" in problems(body, CASES, "c2")[0]
    assert "changed" in problems(body, [CASES[0] | {"turns": ["other"]}, *CASES[1:]], "c1")[0]
    assert any("without a result" in p for p in problems(body | {"records": records[1:]}, CASES, "c1"))
    edited = [records[0] | {"passed": False}, *records[1:]]
    assert any("summary" in p for p in problems(body | {"records": edited}, CASES, "c1"))


def test_two_judges_are_never_mixed_and_the_judge_pauses(log, monkeypatch, tmp_path, fake):
    monkeypatch.setenv("LLM_API_KEY", "x")
    monkeypatch.setenv("LLM_BASE_URL", fake.url)
    monkeypatch.setenv("JUDGE_MODEL", "fake")
    monkeypatch.setenv("LLM_DAILY_REQUESTS", "4")
    rows = [{"key": f"k{i}", "request": "r", "tool_record": "t", "reply": "a"} for i in range(5)]
    path = tmp_path / "labels.json"
    assert "test budget used" in asyncio.run(judge.judge(rows, path))
    assert fake.requests == 3 and len(json.loads(path.read_text())) == 4
    monkeypatch.setenv("JUDGE_MODEL", "other")
    with pytest.raises(SystemExit):
        asyncio.run(judge.judge(rows, path))


def test_code_version_ignores_line_endings(monkeypatch, tmp_path):
    from ai_agent import versions
    out = []
    for ending in (b"\n", b"\r\n"):
        (tmp_path / "ai_agent").mkdir(exist_ok=True)
        (tmp_path / "ai_agent" / "a.py").write_bytes(b"x = 1" + ending)
        monkeypatch.setattr(versions, "ROOT", tmp_path)
        versions.code.cache_clear()
        out.append(versions.code())
    versions.code.cache_clear()
    assert out[0] == out[1]
