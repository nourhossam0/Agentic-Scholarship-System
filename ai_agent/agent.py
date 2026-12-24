"""StudyQA agent service: owns the MCP connection, the Qwen model, the LangGraph graph and its
PostgreSQL checkpointer. The web backend calls run_turn() with an AUTHENTICATED user."""
from __future__ import annotations

import logging
import asyncio
import os
import time
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from mcp_server.config import get_settings

from . import llm as llm_mod
from . import intent, local_tools, prompts, quota, telemetry, versions
from .config import AgentSettings
from .graph import build_graph, partial_response
from .mcp_adapter import MCPToolbox, MCPUnavailable

log = logging.getLogger("studyqa.agent")
TEST_WAIT_SECONDS = 300


class StudyQAAgent:
    def __init__(self, settings: AgentSettings | None = None):
        self.settings = settings or AgentSettings()
        self.toolbox = MCPToolbox(self.settings)
        self.pool: AsyncConnectionPool | None = None
        self.graph = None
        self.startup_error: str | None = None

    async def start(self) -> None:
        try:
            await self.toolbox.connect()  # dynamic tool discovery
        except MCPUnavailable as exc:
            self.startup_error = str(exc)
            log.error("MCP server unavailable at startup")
            return
        self.pool = AsyncConnectionPool(get_settings().database_url, min_size=1, max_size=5, open=False,
                                        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row})
        try:
            await self.pool.open(wait=True, timeout=20)
        except Exception:  # never echo connection errors: they can contain the DSN
            await self.pool.close()
            self.pool = None
            self.startup_error = "database_unavailable: could not open the conversation-state pool"
            log.error("Checkpoint database pool could not be opened")
            return
        saver = AsyncPostgresSaver(self.pool)
        await saver.setup()  # creates/updates LangGraph's own checkpoint tables (idempotent)
        self.graph = build_graph(llm_mod.build_llm(self.settings), self.toolbox, self.settings, saver)

    async def stop(self) -> None:
        await self.toolbox.close()
        if self.pool is not None:
            await self.pool.close()

    async def status(self) -> dict:
        h = await llm_mod.health(self.settings)
        s = self.settings
        limits = quota.state(quota.provider(s.llm_base_url), s.model_name) if s.hosted else None
        return {"code": versions.code(), "data": await versions.data(self.pool), "quota": limits,
                "provider": quota.provider(s.llm_base_url) if s.hosted else "ollama", "mcp": self.toolbox.connected, "mcp_tools": self.toolbox.exposed_tools(), "llm": h,
                "model": self.settings.model_name, "hosted": self.settings.hosted,
                "prompt_version": prompts.version(), "version": telemetry.app_version(),
                "guards": {k: os.getenv(f"{k.upper()}_GUARD", "on").strip().lower() != "off" for k in ("input", "output")}, "ready": bool(self.graph and self.toolbox.connected and h["model"]),
                "startup_error": self.startup_error}

    async def run_turn(self, *, user_id: int, student_id: int, conversation_id: str, text: str,
                       fault: dict | None = None, scenario: str | None = None, autonomy: str = "automatic", purpose: str = "manual") -> AsyncIterator[dict]:
        """Traced wrapper around one student turn; see _run_turn."""
        started, final, model_used = time.monotonic(), {}, False
        category, language = intent.topic(text)
        telemetry.count("studyqa_requests", category=category, language=language, synthetic=str(scenario is not None).lower())
        span = telemetry.start_turn(conversation_id, **{"session.synthetic": scenario is not None, "session.scenario": scenario,
                                                        "fault.injected": (fault or {}).get("kind")})
        try:
            async with aclosing(self._run_turn(user_id=user_id, student_id=student_id, conversation_id=conversation_id,
                                               text=text, fault=fault, autonomy=autonomy, purpose=purpose)) as events:
                async for event in events:
                    if event["type"] == "final":
                        final = event
                        model_used = event.pop("model_used", False)
                        event["route"] = "model" if model_used else "deterministic"
                    yield event
        finally:
            error = final.get("error") if final else {"code": "cancelled"}
            telemetry.end_turn(conversation_id, span, started, route="model" if model_used else "deterministic",
                               error=error, synthetic=scenario is not None)

    async def _run_turn(self, *, user_id: int, student_id: int, conversation_id: str, text: str,
                        fault: dict | None, autonomy: str, purpose: str) -> AsyncIterator[dict]:
        """Run one student message. Yields progress events, ending with {'type': 'final', ...}.
        conversation_id must already be verified to belong to user_id (done by the API layer)."""
        if self.graph is None:
            yield {"type": "final", "content": "The assistant is not available: " + (self.startup_error or "not started."),
                   "error": {"code": "agent_unavailable"}, "tools": []}
            return
        config = {"configurable": {"thread_id": conversation_id}, "recursion_limit": 4 * self.settings.max_tool_rounds + 10}
        # A test turn may have to wait for the hosted model's minute limit; a person gets the normal time.
        allowed = self.settings.request_timeout_s + (TEST_WAIT_SECONDS if purpose != "manual" and self.settings.hosted else 0)
        deadline = time.monotonic() + allowed
        hard_deadline = deadline + 2  # allow the graph to checkpoint completed results and finalize
        inputs = {"messages": [HumanMessage(text)], "user_id": user_id, "student_id": student_id,
                  "conversation_id": conversation_id, "request_deadline": deadline, "fault": fault, "autonomy": autonomy, "purpose": purpose}
        final: dict[str, Any] = {}
        results, extracted = [], {}
        error, model_used, usage = None, False, {}
        try:
            async with asyncio.timeout(max(0, deadline - time.monotonic())):
                previous = (await self.graph.aget_state(config)).values
            if any(previous.get(k) is not None and previous[k] != inputs[k]
                   for k in ("user_id", "student_id", "conversation_id")):
                yield {"type": "final", "content": "This conversation is not available.",
                       "error": {"code": "authorization_failed"}, "tools": []}
                return
            async with aclosing(self.graph.astream(inputs, config, stream_mode="updates")) as stream:
                while True:
                    try:
                        async with asyncio.timeout(max(0, hard_deadline - time.monotonic())):
                            update = await anext(stream)
                    except StopAsyncIteration:
                        break
                    for node, data in update.items():
                        if not data:
                            continue
                        if "error" in data:
                            error = data["error"]
                        usage = data.get("usage") or usage
                        if node == "load_context":
                            model_used = data.get("search_plan") is None
                        if node == "agent":
                            for m in data.get("messages", []):
                                if isinstance(m, AIMessage) and m.tool_calls:
                                    for c in m.tool_calls:
                                        yield {"type": "tool_start", "name": c["name"], "arguments": c.get("args")}
                        elif node == "tools":
                            results = data.get("tool_results") or []
                            extracted = data.get("extracted_information") or {}
                            for r in data.get("tool_events") or []:
                                yield {"type": "tool_end", "name": r["name"], "ok": r["ok"], "error": r.get("error"),
                                       "duration_ms": r.get("duration_ms")}
                        elif node == "finalize":
                            final = data
        except TimeoutError:
            error = {"code": "request_timeout", "stage": "graph"}
            log.warning("request timeout stage=graph completed_tools=%d", len(results))
            yield {"type": "final", "content": partial_response(error, results), "model_used": model_used, "usage": usage,
                   "error": error, "tools": results, "extracted": extracted}
            return
        except Exception as exc:
            log.error("agent turn failed during graph execution or state retrieval type=%s", type(exc).__name__)
            error = {"code": "agent_error"}
            yield {"type": "final", "content": partial_response(error, results),
                   "error": error, "tools": results, "extracted": extracted}
            return
        log.info("turn elapsed_ms=%d completed_tools=%d error=%s",
                 (time.monotonic() - deadline + allowed) * 1000,
                 len(results), (error or {}).get("code"))
        yield {"type": "final", "content": final.get("final_response") or "", "model_used": model_used, "usage": usage,
               "error": error, "tools": results, "extracted": extracted, "escalation": final.get("escalation")}

    async def approve_action(self, student_id: int, action_id: str) -> dict:
        """Student pressed Approve in the UI: execute the prepared change with the server-held code."""
        if held := self.toolbox.held.pop(action_id, student_id):
            name, args = held
            if name == local_tools.SAVE_TOOL_NAME:
                ok, data, error, _, _ = await local_tools.save_student_information(student_id, args)
                return {"ok": ok, "data": {"summary": local_tools.describe(name, args), "tool": name, "result": data}, "error": error}
            r = await self.toolbox.call(name, args, student_id, from_model=False)
            return {"ok": r.ok, "data": {"summary": local_tools.describe(name, args), "tool": name, "result": r.data}, "error": r.error}
        code = self.toolbox.pending.pop(action_id, student_id)
        if code is None:
            return {"ok": False, "error": {"code": "not_found", "message": "This approval expired or does not exist. Ask the assistant again."}}
        r = await self.toolbox.call("confirm_application_action", {"action_id": action_id, "confirmation_code": code},
                                    student_id, from_model=False)
        return {"ok": r.ok, "data": r.data, "error": r.error}

    async def cancel_action(self, student_id: int, action_id: str) -> dict:
        if action_id.startswith("held-"):
            found = self.toolbox.held.pop(action_id, student_id)
            return {"ok": bool(found), "data": {"result": "cancelled"}, "error": None if found else {"code": "not_found", "message": "This approval expired or does not exist."}}
        self.toolbox.pending.pop(action_id, student_id)
        r = await self.toolbox.call("cancel_application_action", {"action_id": action_id}, student_id, from_model=False)
        return {"ok": r.ok, "data": r.data, "error": r.error}

    async def call_tool_direct(self, name: str, args: dict, student_id: int | None) -> dict:
        """Used by the UI pages (program explorer, comparison, applications) to call the same MCP
        tools without the LLM. confirm_application_action is never reachable this way."""
        if name == "confirm_application_action":
            return {"ok": False, "error": {"code": "forbidden", "message": "Use the approve endpoint."}}
        r = await self.toolbox.call(name, args, student_id, from_model=False)
        return {"ok": r.ok, "data": r.data, "error": r.error}
