"""The 17-step end-to-end scenario through the REAL HTTP API of a running backend
(python -m backend.main) with the real Ollama model, MCP server and PostgreSQL.

Skipped (never faked) if the backend is not running or the model is not ready.
Uses unique @studyqa.test accounts that are deleted afterwards. A step log is written to
reports/e2e_results.json.
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import httpx
import pytest

from conftest import TEST_DOMAIN, cleanup_test_accounts, requires_db

pytestmark = [requires_db, pytest.mark.llm]
BASE = os.getenv("STUDYQA_BASE_URL", "http://127.0.0.1:8000")
H = {"x-studyqa-request": "1"}
REPORT = Path(__file__).resolve().parents[1] / "reports" / "e2e_results.json"
LOG: dict[str, list] = {}


@pytest.fixture(scope="module")
def backend():
    try:
        st = httpx.get(f"{BASE}/api/health", timeout=10).json()
    except httpx.HTTPError:
        pytest.skip(f"backend not running at {BASE}")
    if not st.get("ready"):
        pytest.skip(f"backend not ready: {st}")
    yield st
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(json.dumps(LOG, ensure_ascii=False, indent=2), encoding="utf-8")


@pytest.fixture
def emails():
    made: list[str] = []
    yield made
    cleanup_test_accounts(made)


def chat(client: httpx.Client, conv_id: str, text: str) -> tuple[list[dict], dict]:
    """Send a chat message; return the streamed progress events and the saved assistant message."""
    events, final = [], None
    with client.stream("POST", f"/api/conversations/{conv_id}/messages", json={"text": text}, timeout=600) as r:
        assert r.status_code == 200, r.read()
        for line in r.iter_lines():
            if line.startswith("data: "):
                ev = json.loads(line[6:])
                (events.append(ev) if ev["type"] != "final" else None)
                final = ev["message"] if ev["type"] == "final" else final
    assert final is not None
    return events, final


def tools_of(msg: dict) -> list[str]:
    return [t["name"] for t in msg["metadata"].get("tools", [])]


def test_17_step_scenario(backend, emails):
    log = LOG.setdefault("scenario", [])
    step = lambda n, desc, **kw: log.append({"step": n, "description": desc, **kw})
    email = f"e2e-{uuid.uuid4().hex[:10]}@{TEST_DOMAIN}"
    emails.append(email)
    password = "e2e-pass-" + uuid.uuid4().hex[:6]
    c = httpx.Client(base_url=BASE, headers=H, timeout=120)

    # 1-2 register with name, email, password
    r = c.post("/api/auth/register", json={"full_name": "Mona Hassan", "email": email, "password": password,
                                           "password_confirm": password})
    assert r.status_code == 201 and "studyqa_session" in c.cookies
    step(1, "new student registers", status=r.status_code)
    step(2, "name, email, password provided", user=r.json()["user"]["name"])
    # 3 skip GPA and university
    r = c.post("/api/onboarding", json={"values": {}})
    assert r.json()["saved"] and r.json()["profile"]["gpa"] is None and r.json()["profile"]["university_name"] is None
    step(3, "onboarding skipped", academic_completeness=r.json()["summary"]["academic_completeness"])
    # 4 enter chat
    conv = c.post("/api/conversations", json={}).json()
    step(4, "chat opened", conversation_id=conv["conversation_id"])
    # 5-11 Arabic request -> program_search -> real results -> interpreted -> cards for the UI
    events, msg = chat(c, conv["conversation_id"], "عايز ماجستير في علوم الحاسب في ألمانيا")
    started = [e for e in events if e["type"] == "tool_start"]
    search = next(t for t in msg["metadata"]["tools"] if t["name"] == "program_search")
    cards = [cd for cd in msg["metadata"]["cards"] if cd["type"] == "programs"]
    step(5, "asked in Arabic for CS Master's in Germany")
    step(6, "model understood the request", arguments=search["arguments"])
    assert any(e["name"] == "program_search" for e in started)
    step(7, "LangGraph routed to program_search", streamed_events=[e["type"] + ":" + e.get("name", "") for e in events])
    assert search["ok"]
    step(8, "MCP client executed the tool", ok=search["ok"], duration_ms=search.get("duration_ms"))
    assert cards and cards[0]["total"] > 0 and cards[0]["programs"][0]["program_id"]
    import psycopg
    from mcp_server.config import get_settings
    with psycopg.connect(get_settings().database_url) as db:
        pid = cards[0]["programs"][0]["program_id"]
        assert db.execute("SELECT name FROM programs WHERE program_id=%s", (pid,)).fetchone()[0] == cards[0]["programs"][0]["name"]
    step(9, "PostgreSQL returned real programs", total=cards[0]["total"], first=cards[0]["programs"][0]["name"])
    assert msg["content"].strip() and not msg["metadata"].get("error")
    step(10, "model interpreted the results", answer=msg["content"][:300])
    page = c.get(f"/api/conversations/{conv['conversation_id']}").json()
    assert page["messages"][-1]["metadata"]["cards"][0]["type"] == "programs"
    assert "programCard" in httpx.get(f"{BASE}/static/app.js").text
    step(11, "frontend receives program cards to display", cards=len(cards[0]["programs"]))
    # 12-13 GPA given in conversation -> validated and saved
    _, msg = chat(c, conv["conversation_id"], "على فكرة المعدل بتاعي 3.2 من 4")
    prof = c.get("/api/profile").json()["profile"]
    step(12, "GPA provided in chat", tools=tools_of(msg))
    assert "save_student_information" in tools_of(msg) and prof["gpa"] == 3.2 and prof["gpa_scale"] == 4
    step(13, "backend validated and saved GPA", gpa=prof["gpa"], gpa_scale=prof["gpa_scale"])
    # 14 logout
    assert c.post("/api/auth/logout").status_code == 200 and c.get("/api/auth/me").status_code == 401
    step(14, "logged out")
    # 15 login again (new client = new browser)
    c2 = httpx.Client(base_url=BASE, headers=H, timeout=120)
    assert c2.post("/api/auth/login", json={"email": email, "password": password}).status_code == 200
    step(15, "logged in again")
    # 16 profile and previous conversation restored
    prof = c2.get("/api/profile").json()["profile"]
    convs = c2.get("/api/conversations").json()["conversations"]
    assert prof["gpa"] == 3.2 and convs[0]["conversation_id"] == conv["conversation_id"] and convs[0]["message_count"] == 4
    step(16, "profile and conversation restored", gpa=prof["gpa"], messages=convs[0]["message_count"])
    # 17 follow-up without repeating the field/country
    _, msg = chat(c2, conv["conversation_id"], "طيب أنهي واحد فيهم بيدرس بالإنجليزي؟")
    called = msg["metadata"]["tools"]
    step(17, "follow-up without repeating information", tools=[t["name"] for t in called],
         arguments=[t["arguments"] for t in called], answer=msg["content"][:300])
    assert msg["content"].strip() and not msg["metadata"].get("error")
    s = next((t for t in called if t["name"] == "program_search"), None)
    if s is not None:   # if it searched again, it must have kept the earlier context
        a = s["arguments"]
        assert str(a.get("country") or a.get("countries")).lower().find("germany") >= 0 or "DE" in str(a)
        assert "comput" in str(a.get("field", "")).lower() or "comput" in str(a.get("keyword", "")).lower()


SPECIAL = [
    ("any_country", "Any country is fine.", lambda p, t: "country" in p["unrestricted_preferences"]),
    ("any_budget", "Any budget.", lambda p, t: "budget" in p["unrestricted_preferences"]),
    ("unknown_gpa", "I don't know my GPA.", lambda p, t: p["gpa"] is None),
    ("anything_suitable", "Show me anything suitable.", lambda p, t: "program_search" in t),
    ("incomplete_profile_search", "Find me a Master's in Data Science in the UK", lambda p, t: "program_search" in t),
    ("multi_tool", "My IELTS is 7.5. Find AI Master's programs in Germany", lambda p, t: {"save_student_information", "program_search"} <= set(t) and p["ielts_score"] == 7.5),
    ("needs_clarification", "Compare them", lambda p, t: "program_comparison" not in t),
]


@pytest.mark.parametrize("name,text,check", SPECIAL, ids=[s[0] for s in SPECIAL])
def test_special_requests(backend, emails, name, text, check):
    email = f"e2e-{uuid.uuid4().hex[:10]}@{TEST_DOMAIN}"
    emails.append(email)
    c = httpx.Client(base_url=BASE, headers=H, timeout=120)
    c.post("/api/auth/register", json={"full_name": "Special Case", "email": email, "password": "special-pass-1",
                                       "password_confirm": "special-pass-1"})
    conv = c.post("/api/conversations", json={}).json()
    _, msg = chat(c, conv["conversation_id"], text)
    prof = c.get("/api/profile").json()["profile"]
    LOG.setdefault("special", []).append({"case": name, "text": text, "tools": tools_of(msg),
                                          "arguments": [t["arguments"] for t in msg["metadata"]["tools"]],
                                          "answer": msg["content"][:300], "error": msg["metadata"].get("error")})
    assert msg["content"].strip() and not msg["metadata"].get("error")
    assert check(prof, tools_of(msg)), msg["content"]
