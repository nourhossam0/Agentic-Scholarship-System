"""Cross-conversation memory: what is written, what is found, and who can see it."""
from __future__ import annotations

import asyncio

import pytest
from langchain_core.messages import AIMessage

from ai_agent import intent, local_tools
from backend.services import memory_service as memory
from conftest import requires_db
from evals.memory import add_student
from mcp_server.errors import NotFound
from test_agent_inference import ScriptedModel, call, make_agent, toolbox, turn  # noqa: F401 (fixture)


def tool(name="program_search", ok=True, args=None, **data):
    return {"name": name, "ok": ok, "arguments": args or {}, "data": data}


ROBOTICS = tool(args={"field": "robotics", "country": "DE", "limit": 10}, programs=[
    {"program_id": 1, "name": "MSc Robotics", "tuition_amount": 777, "application_deadline": "2027-01-15", "university": {"name": "TU X"}}])


def test_write_policy():
    kept = memory.records([ROBOTICS])
    assert kept[0]["summary"] == "Searched programs: country Germany, field robotics: results: MSc Robotics (TU X)"
    assert "777" not in kept[0]["summary"] and "2027" not in kept[0]["summary"]
    assert memory.records([tool("read_document", text="private letter", file_name="x.txt"), tool(ok=False, args={"field": "x"}),
                           tool("create_application", application_id=3), tool("save_student_information", saved={"gpa": 3})]) == []


def test_recall_requests():
    for text in ("What did I search for last time?", "Which robotics programs did I look at before?", "What do you remember about scholarships?"):
        assert intent.direct_plan(text)["tool"] == "recall_memory", text
    assert intent.direct_plan("What did I search for last time and is it cheaper now?") is None
    assert "recall_memory" in intent.initial_tools("Compare the ones I looked at last week", {"recall_memory", "program_comparison"})
    assert "recall_memory" not in intent.initial_tools("Find robotics programs with a deadline before June", {"recall_memory", "program_search"})


def test_agent_uses_the_session_user_and_cites_the_source(toolbox, monkeypatch):  # noqa: F811
    seen = []

    def recall(user_id, query, limit=5):
        seen.append(user_id)
        return {"memories": [{"memory_id": 1, "created_at": "2026-12-01", "kind": "program_search", "summary": "Searched programs: field robotics",
                              "conversation_id": "c", "conversation": "Robots"}], "method": "matching", "note": ""}
    monkeypatch.setattr(local_tools.memory_service, "recall", recall)
    final = asyncio.run(turn(make_agent(toolbox, ScriptedModel()), "What did I search for last time?"))
    assert "2026-12-01: Searched programs: field robotics (from \"Robots\")" in final["content"]
    model = ScriptedModel(call("recall_memory", {"query": "robotics", "user_id": 99}), call("recall_memory", {"query": "robotics"}, "again"), AIMessage("On 2026-12-01 you searched for robotics."))
    final = asyncio.run(turn(make_agent(toolbox, model), "Remember the robots I looked at last week? Tell me about them."))
    assert [t["ok"] for t in final["tools"]] == [False, True]  # the model cannot name a user
    assert "On 2026-12-01" in final["content"] and seen == [1, 1]


@requires_db
def test_isolation_refresh_expiry_and_deletion(tx_conn):
    user, other = add_student(tx_conn), add_student(tx_conn)
    chat = lambda u: tx_conn.execute("INSERT INTO conversations (user_id) VALUES (%s) RETURNING conversation_id::text", (u,)).fetchone()["conversation_id"]  # noqa: E731
    first, second = chat(user), chat(user)
    memory.remember(user, first, [ROBOTICS])
    memory.remember(user, second, [ROBOTICS])
    found = memory.recall(user, "robotics")
    assert found["method"] == "matching" and [m["conversation_id"] for m in found["memories"]] == [second]
    assert memory.recall(other, "robotics")["memories"] == []
    assert memory.recall(user, "marine biology")["method"] == "most_recent"
    assert memory.fulltext(user, "'; DROP TABLE memories; -- | & !") == []
    with pytest.raises(NotFound):
        memory.forget(other, found["memories"][0]["memory_id"])
    tx_conn.execute("UPDATE memories SET expires_at = now() - interval '1 day' WHERE user_id = %s", (user,))
    assert memory.recall(user, "robotics")["memories"] == []
    memory.remember(user, second, [ROBOTICS])
    tx_conn.execute("DELETE FROM conversations WHERE conversation_id = %s", (second,))
    assert memory.recent(user) == []


def test_other_names_of_a_subject_are_added_only_when_it_is_mentioned():
    from backend.services.memory_service import expand
    assert "robotics" in expand("the robots one") and "Germany".lower() in expand("\u0628\u0631\u0627\u0645\u062c \u0641\u064a \u0623\u0644\u0645\u0627\u0646\u064a\u0627")
    assert expand("what did I open yesterday") == "what did I open yesterday"
