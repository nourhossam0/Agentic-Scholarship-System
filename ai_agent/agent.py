"""StudyQA agent service: owns the MCP connection, the Qwen model, the LangGraph graph and its
PostgreSQL checkpointer. The web backend calls run_turn() with an AUTHENTICATED user."""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from mcp_server.config import get_settings

from . import llm as llm_mod
from .config import AgentSettings
from .graph import build_graph
from .mcp_adapter import MCPToolbox, MCPUnavailable

log = logging.getLogger("studyqa.agent")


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
        return {"mcp": self.toolbox.connected, "mcp_tools": self.toolbox.exposed_tools(), "llm": h,
                "model": self.settings.ollama_model, "ready": bool(self.graph and self.toolbox.connected and h["model"]),
                "startup_error": self.startup_error}

    async def run_turn(self, *, user_id: int, student_id: int, conversation_id: str, text: str) -> AsyncIterator[dict]:
        """Run one student message. Yields progress events, ending with {'type': 'final', ...}.
        conversation_id must already be verified to belong to user_id (done by the API layer)."""
        if self.graph is None:
            yield {"type": "final", "content": "The assistant is not available: " + (self.startup_error or "not started."),
                   "error": {"code": "agent_unavailable"}, "tools": []}
            return
        config = {"configurable": {"thread_id": conversation_id}, "recursion_limit": 4 * self.settings.max_tool_rounds + 10}
        inputs = {"messages": [HumanMessage(text)], "user_id": user_id, "student_id": student_id,
                  "conversation_id": conversation_id}
        final: dict[str, Any] = {}
        try:
            async for update in self.graph.astream(inputs, config, stream_mode="updates"):
                for node, data in update.items():
                    if not data:
                        continue
                    if node == "agent":
                        for m in data.get("messages", []):
                            if isinstance(m, AIMessage) and m.tool_calls:
                                for c in m.tool_calls:
                                    yield {"type": "tool_start", "name": c["name"], "arguments": c.get("args")}
                    elif node == "tools":
                        n = len(data.get("messages", []))
                        for r in (data.get("tool_results") or [])[-n:]:
                            yield {"type": "tool_end", "name": r["name"], "ok": r["ok"], "error": r.get("error"),
                                   "duration_ms": r.get("duration_ms")}
                    elif node == "finalize":
                        final = data
        except Exception:
            log.exception("agent turn failed")
            yield {"type": "final", "content": "Something went wrong while processing your message. Nothing was changed.",
                   "error": {"code": "agent_error"}, "tools": []}
            return
        state = (await self.graph.aget_state(config)).values
        yield {"type": "final", "content": final.get("final_response") or state.get("final_response") or "",
               "error": state.get("error"), "tools": state.get("tool_results") or [],
               "extracted": state.get("extracted_information") or {}}

    async def approve_action(self, student_id: int, action_id: str) -> dict:
        """Student pressed Approve in the UI: execute the prepared change with the server-held code."""
        code = self.toolbox.pending.pop(action_id, student_id)
        if code is None:
            return {"ok": False, "error": {"code": "not_found", "message": "This approval expired or does not exist. Ask the assistant again."}}
        r = await self.toolbox.call("confirm_application_action", {"action_id": action_id, "confirmation_code": code},
                                    student_id, from_model=False)
        return {"ok": r.ok, "data": r.data, "error": r.error}

    async def cancel_action(self, student_id: int, action_id: str) -> dict:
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
