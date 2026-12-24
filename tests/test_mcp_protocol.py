"""Server startup, discovery and invocation through the MCP protocol."""
from __future__ import annotations

import asyncio
import json
import os
import sys

from mcp import Client
from mcp.client.stdio import StdioServerParameters

from conftest import ROOT, requires_db

EXPECTED_TOOLS = {"program_search", "get_program_details", "profile_extraction", "eligibility", "program_comparison", "create_application",
                  "get_application_status", "update_application_status", "confirm_application_action",
                  "cancel_application_action", "manage_application_documents", "get_application_deadlines",
                  "scholarship_search", "scholarship_match", "read_document", "application_readiness"}


def _error_payload(result) -> dict:
    assert result.is_error
    text = result.content[0].text
    return json.loads(text.partition(": ")[2])


def run(coro):
    return asyncio.run(coro)


def stdio_params(env: dict | None = None) -> StdioServerParameters:
    return StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.server"], cwd=str(ROOT), env=env or dict(os.environ))   # else the server would read .env, the live database


def test_stdio_startup_and_discovery():
    async def go():
        async with Client(stdio_params()) as c:
            assert c.server_info.name == "Master Admission System"
            tools = {t.name: t for t in (await c.list_tools()).tools}
            assert set(tools) == EXPECTED_TOOLS
            for t in tools.values():
                assert t.description and t.input_schema["type"] == "object"
            assert tools["program_comparison"].input_schema["required"] == ["program_ids"]
            assert tools["program_search"].annotations.read_only_hint is True
            assert tools["update_application_status"].annotations.read_only_hint is False
    run(go())


@requires_db
def test_stdio_invocation_and_empty_result():
    async def go():
        async with Client(stdio_params()) as c:
            r = await c.call_tool("program_search", {"country": "DE", "limit": 2})
            assert not r.is_error
            assert r.structured_content["returned"] == 2
            assert all(p["university"]["country"] == "DE" for p in r.structured_content["programs"])
            r = await c.call_tool("program_search", {"field": "zz-no-such-field-zz"})
            assert not r.is_error and r.structured_content["total_matches"] == 0
            assert "No programs match these filters." in r.structured_content["notes"]
    run(go())


def test_stdio_invalid_inputs():
    async def go():
        async with Client(stdio_params()) as c:
            r = await c.call_tool("program_search", {"limit": 0})            # schema constraint
            assert r.is_error
            r = await c.call_tool("program_search", {"max_tuition": 1000})   # model rule
            assert _error_payload(r)["code"] == "invalid_input"
            r = await c.call_tool("program_comparison", {"program_ids": [1]})
            assert r.is_error
            r = await c.call_tool("eligibility", {"program_id": 1})          # neither student_id nor profile
            assert _error_payload(r)["code"] == "invalid_input"
    run(go())


def test_stdio_database_unavailable(tmp_path):
    """Server keeps running and returns a structured error without leaking the connection string."""
    import os
    env = {**os.environ, "DATABASE_URL": "postgresql://nobody:secret-pw@127.0.0.1:1/none", "DB_CONNECT_TIMEOUT_SECONDS": "2"}

    async def go():
        async with Client(stdio_params(env)) as c:
            r = await c.call_tool("program_search", {"country": "DE"})
            err = _error_payload(r)
            assert err["code"] == "database_unavailable"
            assert "secret-pw" not in r.content[0].text
            assert len((await c.list_tools()).tools) == len(EXPECTED_TOOLS)  # still alive
    run(go())


def test_in_process_write_flow_through_protocol(tx_conn, make_student, program_ids):
    """Writes through the MCP layer, inside the rolled-back test transaction."""
    from mcp_server.server import mcp
    sid = make_student()

    async def go():
        async with Client(mcp) as c:
            r = await c.call_tool("create_application", {"student_id": sid, "program_id": program_ids[0],
                                                         "required_documents": ["CV"]})
            assert not r.is_error, r.content
            app_id = r.structured_content["application_id"]
            r = await c.call_tool("get_application_status", {"application_id": app_id, "student_id": sid})
            assert r.structured_content["status"] == "draft"
            r = await c.call_tool("get_application_status", {"application_id": app_id, "student_id": sid + 10_000_000})
            assert _error_payload(r)["code"] == "not_found"
    run(go())
