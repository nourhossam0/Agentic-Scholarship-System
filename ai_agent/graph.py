r"""LangGraph workflow.

    START -> load_context -> agent --(tool calls?)--> tools -> agent ... -> finalize -> END
                                 \----(answer / error)----------------> finalize

* load_context: reads the student's profile, preferences and recent searches from PostgreSQL.
* agent:        Qwen3 (Ollama) with every discovered MCP tool + save_student_information bound.
                The model alone decides which tools to call (no keyword routing).
* tools:        validates arguments against the original schemas, injects the authenticated
                student, executes through the MCP client (or the backend for profile saves),
                and returns compact results to the model.
* finalize:     produces final_response; errors become an honest message, never a fake success.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph

from backend.services import conversation_service, student_service

from . import local_tools, prompts
from .config import AgentSettings
from .llm import clean
from .mcp_adapter import MCPToolbox, ToolCallResult
from .state import StudentState

log = logging.getLogger("studyqa.agent")

ERROR_TEXT = {
    "llm_unavailable": ("The AI model is not available right now (Ollama is not running or the model is not loaded). "
                        "Please try again in a moment."),
    "llm_timeout": "The AI model took too long to answer. Please try again, maybe with a shorter question.",
    "llm_error": "The AI model returned an error, so I could not complete your request.",
    "max_rounds": "I needed too many steps to answer this. Here is what I found so far.",
}


def _trim_history(messages: list[BaseMessage], keep: int) -> list[BaseMessage]:
    """Last `keep` messages, starting at a human turn so no tool result is orphaned; older tool
    results are shortened (the current turn's results are kept whole)."""
    if len(messages) > keep:
        start = len(messages) - keep
        while start < len(messages) and not isinstance(messages[start], HumanMessage):
            start += 1
        messages = messages[start:]
    last_human = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=0)
    out = []
    for i, m in enumerate(messages):
        if isinstance(m, ToolMessage) and i < last_human and len(str(m.content)) > 900:
            m = ToolMessage(content=str(m.content)[:900] + " ...(older result shortened)", tool_call_id=m.tool_call_id, name=m.name)
        out.append(m)
    return out


def build_graph(llm, toolbox: MCPToolbox, settings: AgentSettings, checkpointer=None):
    tools = toolbox.langchain_tools() + [local_tools.langchain_tool()]
    llm_with_tools = llm.bind_tools(tools)
    tool_names = {t.name for t in tools}

    async def load_context(state: StudentState) -> dict:
        student_id = state["student_id"]
        profile = await asyncio.to_thread(student_service.get_profile, student_id)
        summary = student_service.profile_summary(profile)
        recent = await asyncio.to_thread(conversation_service.recent_searches, state["user_id"], 3, state.get("conversation_id"))
        prefs = {k: profile.get(k) for k in student_service.PREFERENCE_FIELDS}
        return {"profile": profile, "preferences": prefs | {"unrestricted": summary["unrestricted"]}, "recent_searches": recent,
                "missing_required_fields": [], "tool_results": [], "tool_rounds": 0, "final_response": None, "error": None,
                "extracted_information": {}, "current_goal": None}

    async def agent(state: StudentState) -> dict:
        profile = state["profile"]
        context = prompts.context_block(profile, student_service.profile_summary(profile), state.get("recent_searches") or [])
        history = _trim_history(list(state["messages"]), settings.history_messages)
        last_round = state.get("tool_rounds", 0) >= settings.max_tool_rounds
        model = llm if last_round else llm_with_tools
        # static prefix first (cacheable), then the per-student context, then the conversation
        msgs: list[BaseMessage] = [SystemMessage(prompts.static_system()), SystemMessage(context)] + history
        if last_round:
            msgs.append(SystemMessage("Tool budget used up: answer now from the tool results above, and say if something is incomplete."))
        try:
            reply = await asyncio.wait_for(model.ainvoke(msgs), timeout=settings.llm_timeout_s)
        except asyncio.TimeoutError:
            return {"error": {"code": "llm_timeout"}}
        except Exception as exc:
            text = str(exc).lower()
            code = "llm_unavailable" if any(s in text for s in ("connect", "refused", "not found", "pull", "11434")) else "llm_error"
            log.warning("LLM call failed: %s", type(exc).__name__)
            return {"error": {"code": code, "detail": type(exc).__name__}}
        if not isinstance(reply, AIMessage):
            reply = AIMessage(content=str(getattr(reply, "content", "")))
        reply.content = clean(reply.content if isinstance(reply.content, str) else json.dumps(reply.content))
        return {"messages": [reply]}

    def route(state: StudentState) -> str:
        if state.get("error"):
            return "finalize"
        last = state["messages"][-1]
        if isinstance(last, AIMessage) and last.tool_calls and state.get("tool_rounds", 0) < settings.max_tool_rounds:
            return "tools"
        return "finalize"

    async def run_tools(state: StudentState) -> dict:
        last: AIMessage = state["messages"][-1]
        results, messages = list(state.get("tool_results") or []), []
        extracted = dict(state.get("extracted_information") or {})
        for call in last.tool_calls:
            name, args = call["name"], call.get("args") or {}
            if name == local_tools.SAVE_TOOL_NAME:
                ok, data, error, repairs, clean_args = await local_tools.save_student_information(state["student_id"], args)
                res = ToolCallResult(name, clean_args, ok, data=data, error=error, repairs=repairs)
                if ok and data:
                    extracted.update(data.get("saved") or {})
            elif name in tool_names:
                res = await toolbox.call(name, args, state["student_id"])
            else:
                res = ToolCallResult(name, args if isinstance(args, dict) else {}, False,
                                     error={"code": "unknown_tool", "message": f"No tool named '{name}'."})
            entry = res.to_dict() | {"raw_arguments": args}
            results.append(entry)
            messages.append(ToolMessage(content=res.for_llm(), tool_call_id=call.get("id") or name, name=name))
            log.info("tool %s ok=%s %dms repairs=%d", name, res.ok, res.duration_ms, len(res.repairs))
        return {"messages": messages, "tool_results": results, "tool_rounds": state.get("tool_rounds", 0) + 1,
                "extracted_information": extracted}

    async def finalize(state: StudentState) -> dict:
        err = state.get("error")
        if err:
            return {"final_response": ERROR_TEXT.get(err["code"], ERROR_TEXT["llm_error"])}
        last = state["messages"][-1]
        text = last.content if isinstance(last, AIMessage) else ""
        if isinstance(last, AIMessage) and last.tool_calls:  # stopped by the round limit
            text = (text + "\n\n" if text else "") + ERROR_TEXT["max_rounds"]
        if not text.strip():
            text = "I could not produce an answer this time. Please rephrase your question."
        return {"final_response": text}

    g = StateGraph(StudentState)
    g.add_node("load_context", load_context)
    g.add_node("agent", agent)
    g.add_node("tools", run_tools)
    g.add_node("finalize", finalize)
    g.add_edge(START, "load_context")
    g.add_edge("load_context", "agent")
    g.add_conditional_edges("agent", route, {"tools": "tools", "finalize": "finalize"})
    g.add_edge("tools", "agent")
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)
