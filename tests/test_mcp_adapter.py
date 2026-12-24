"""MCP adapter against the real MCP server subprocess: discovery, conversion, execution,
student injection, confirmation-code handling and failures."""
from __future__ import annotations

import asyncio
import sys

import psycopg
import pytest

from ai_agent.config import AgentSettings
from ai_agent.mcp_adapter import MCPToolbox, MCPUnavailable, model_description
from mcp_server.config import get_settings

from conftest import new_test_email, requires_db

def run(coro):
    return asyncio.run(coro)


async def _with_toolbox(fn, settings=None):
    tb = MCPToolbox(settings)
    await tb.connect()
    try:
        return await fn(tb)
    finally:
        await tb.close()


def test_discovery_and_conversion():
    async def go(tb):
        assert len(tb.tools) == 15
        exposed = tb.exposed_tools()
        assert set(exposed) == set(tb.tools) - {"confirm_application_action", "profile_extraction"}
        lc = {t.name: t for t in tb.langchain_tools()}
        assert set(lc) == set(exposed)
        for name, t in lc.items():
            assert t.description == model_description(tb.tools[name].description)
            assert "USE" in t.description and "ARGUMENTS:" not in t.description
            schema = t.args_schema
            assert schema["type"] == "object" and "student_id" not in schema["properties"]
        assert "actor" not in lc["update_application_status"].args_schema["properties"]
        assert set(tb.tools["program_search"].input_schema["properties"]) - {"student_id"} == set(lc["program_search"].args_schema["properties"])
        from langchain_core.utils.function_calling import convert_to_openai_tool
        oa = convert_to_openai_tool(lc["program_search"])
        assert oa["function"]["parameters"]["properties"]["limit"]["type"] == "integer"
    run(_with_toolbox(go))


@requires_db
def test_execution_types_and_errors():
    async def go(tb):
        r = await tb.call("program_search", {"country": "Germany", "limit": "3", "include_unknown_tuition": "true"}, None)
        assert r.ok and r.data["returned"] <= 3 and len(r.repairs) == 2
        assert '"program_url"' not in r.for_llm()            # compacted for the model
        r = await tb.call("program_search", {"limit": 0}, None)
        assert not r.ok and r.error["code"] == "invalid_input"
        r = await tb.call("program_search", {"colour": "red"}, None)
        assert not r.ok and r.error["code"] == "invalid_arguments"
        r = await tb.call("no_such_tool", {}, None)
        assert r.error["code"] == "unknown_tool"
        r = await tb.call("confirm_application_action", {"action_id": "x", "confirmation_code": "123456"}, 1)
        assert r.error["code"] == "unknown_tool"              # the model can never confirm
        r = await tb.call("program_search", {"field": "zz-nothing-zz"}, None)
        assert r.ok and r.data["total_matches"] == 0
    run(_with_toolbox(go))


@requires_db
def test_student_injection_ignores_model_supplied_id(test_emails):
    email = new_test_email(test_emails)
    with psycopg.connect(get_settings().database_url) as conn:
        sid = conn.execute("INSERT INTO students (name, email, ielts_score) VALUES ('Inject Test', %s, 7.0) RETURNING student_id",
                           (email,)).fetchone()[0]
        pid = conn.execute("SELECT program_id FROM programs ORDER BY program_id LIMIT 1").fetchone()[0]

    async def go(tb):
        r = await tb.call("eligibility", {"program_id": pid, "student_id": 999999}, sid)
        assert r.ok and r.data["student_id"] == sid           # model's student_id discarded
        r = await tb.call("eligibility", {"program_id": pid}, None)
        assert not r.ok and "logged-in" in str(r.error)
        r = await tb.call("profile_extraction", {"gpa": 3, "save": True}, sid)
        assert not r.ok and r.error["code"] == "unknown_tool"
        r = await tb.call("profile_extraction", {"gpa": 3, "save": True}, sid, from_model=False)
        assert r.ok and r.data["action"] == "extracted_only"  # save is pinned to false
    run(_with_toolbox(go))


@requires_db
def test_confirmation_code_never_reaches_model(test_emails):
    email = new_test_email(test_emails)
    with psycopg.connect(get_settings().database_url) as conn:
        sid = conn.execute("INSERT INTO students (name, email) VALUES ('Confirm Test', %s) RETURNING student_id", (email,)).fetchone()[0]
        pid = conn.execute("SELECT program_id FROM programs ORDER BY program_id LIMIT 1").fetchone()[0]

    async def go(tb):
        app = await tb.call("create_application", {"program_id": pid}, sid)
        assert app.ok
        prep = await tb.call("update_application_status", {"application_id": app.data["application_id"], "new_status": "withdrawn"}, sid)
        assert prep.ok and prep.data["result"] == "confirmation_required"
        assert "confirmation_code" not in prep.data and "confirmation_code" not in prep.for_llm()
        status = await tb.call("get_application_status", {"application_id": app.data["application_id"]}, sid)
        assert status.data["status"] == "draft"               # nothing changed
        code = tb.pending.pop(prep.data["action_id"], sid + 1)
        assert code is None                                    # another student cannot take the code
        code = tb.pending.pop(prep.data["action_id"], sid)
        done = await tb.call("confirm_application_action", {"action_id": prep.data["action_id"], "confirmation_code": code}, sid,
                             from_model=False)
        assert done.ok and done.data["new_status"] == "withdrawn"
    run(_with_toolbox(go))


def test_mcp_server_unavailable():
    bad = AgentSettings(mcp_command=sys.executable, mcp_args=["-c", "import sys; sys.exit(3)"])
    with pytest.raises(MCPUnavailable):
        run(MCPToolbox(bad).connect())


@requires_db
def test_reconnect_after_server_dies():
    async def go(tb):
        await tb._stack.aclose()          # simulate the server going away
        tb._stack = tb._client = None
        r = await tb.call("program_search", {"limit": 1}, None)
        assert r.ok                       # reconnected transparently
    run(_with_toolbox(go))
