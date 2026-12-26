"""The words that say how sure a fact is, the delete confirmation, the trace cases and the second judge rules."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUN = r"""
const fs = require('fs'), vm = require('vm');
const ctx = {URL, document:{getElementById:()=>({addEventListener(){}}), addEventListener(){}}, window:{addEventListener(){}}, location:{hash:''}, console};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8').replace(/\nrouter\(\);\s*$/, '\n'), ctx);
const {p, today} = JSON.parse(fs.readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(Object.fromEntries(ctx.trustRows(p, new Date(today)))));
"""
FEE = {"status": "fee", "amount": 100, "academic_year": "2026/27", "checked_on": "2026-12-24", "text": "100 EUR"}
GOOD = {"review": {"status": "active", "requirements_status": "verified", "checked_on": "2026-12-24", "requirements_text": None}, "costs": [FEE],
        "application_deadline": "2027-03-01", "deadline_status": "official", "official_deadlines": [{}], "admission_requirements": [{}],
        "languages": ["en"], "duration_months": 24}


def levels(today="2026-12-26", **change):
    done = subprocess.run(["node", "-e", RUN], input=json.dumps({"p": GOOD | change, "today": today}), text=True, encoding="utf-8",
                          capture_output=True, check=True, timeout=20, cwd=ROOT)
    return {k: v[0] for k, v in json.loads(done.stdout).items()}


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_each_fact_gets_the_word_that_its_source_allows():
    assert levels() == {"Program": "verified", "Tuition": "verified", "Deadline": "verified", "Admission requirements": "verified", "Language and duration": "estimated"}
    assert levels(costs=[])["Tuition"] == "unknown"
    assert levels(costs=[FEE | {"status": "inaccessible"}])["Tuition"] == "unknown"
    assert levels(costs=[FEE, FEE | {"status": "not_published"}])["Tuition"] == "incomplete"
    assert levels(costs=[FEE | {"academic_year": "2025/26"}])["Tuition"] == "outdated"
    assert levels(today="2027-08-01")["Tuition"] == "outdated"   # checked too long ago
    assert levels(application_deadline=None, deadline_status="missing")["Deadline"] == "outdated"   # only past dates are known
    assert levels(application_deadline=None, deadline_status="missing", official_deadlines=[])["Deadline"] == "unknown"
    assert levels(deadline_status="estimated")["Deadline"] == "estimated"
    partial = GOOD["review"] | {"requirements_status": "partial"}
    assert levels(review=partial)["Admission requirements"] == "incomplete"
    assert levels(review=partial, admission_requirements=[])["Admission requirements"] == "unknown"
    assert levels(review=GOOD["review"] | {"status": "unresolved"})["Program"] == "unknown"
    assert levels(review=None, tuition_amount=5, costs=[], requirements_text="x")["Program"] == "estimated"


def test_deleting_a_memory_needs_a_confirmation():
    import asyncio

    from fastapi import HTTPException

    from backend.api import oversight
    with pytest.raises(HTTPException) as e:   # stops before it touches the database
        asyncio.run(oversight.forget(1, user=None))
    assert e.value.status_code == 409 and e.value.detail["code"] == "confirmation_required"


def test_trace_cases_name_their_trace_and_stay_apart_from_the_reported_set():
    from evals.run import load
    traces = load("traces")
    assert traces and all(len(c["origin"]["trace_id"]) == 32 and c["origin"]["injected_fault"] in c["fault"] for c in traces)
    assert len(load("all")) == 70 and not {c["id"] for c in traces} & {c["id"] for c in load("all")}


def test_new_judge_rules_and_sample():
    from evals import judge
    for text in judge.QUESTIONS.values():   # the person and the judge read the same rules
        assert text in judge.RULES2
    row = lambda i, run, ok: {"id": i, "run": run, "passed": ok, "route": "model", "calls": [], "cards": [], "reply": f"{i} {run}"}  # noqa: E731
    result = {"records": [row(f"d{n:02}", r, n % 3 > 0) for n in range(1, 40) for r in range(1, 6)]}
    chosen = judge.pick_fresh([result])
    assert chosen == judge.pick_fresh([result]) and len({c["key"] for c in chosen}) == len(chosen) == 25
    failed = [c for c in chosen if int(c["key"][1:3]) % 3 == 0]
    assert len(failed) == 12 and max(sum(c["key"][:3] == k["key"][:3] for c in chosen) for k in chosen) <= 2


def test_only_two_password_hashes_run_at_once(monkeypatch):
    import threading
    import time

    from backend import security
    running, most, lock = [0], [0], threading.Lock()

    class Slow:
        def hash(self, _password):
            with lock:
                running[0] += 1
                most[0] = max(most[0], running[0])
            time.sleep(.02)
            with lock:
                running[0] -= 1
            return "x"
    monkeypatch.setattr(security, "_hasher", Slow())
    threads = [threading.Thread(target=security.hash_password, args=("p",)) for _ in range(10)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert most[0] == 2
