"""Bridge between the LangGraph agent and the existing MCP server.

* Starts the MCP server over stdio and discovers its tools at startup (nothing is hard-coded
  about the catalogue except the security policy below).
* Converts each MCP tool into a LangChain StructuredTool whose JSON schema is a flattened view of
  the original MCP schema (Ollama drops anyOf/$ref); calls are validated against the ORIGINAL schema.
* Executes calls through the MCP client with a timeout and one reconnect attempt for reads.

Security policy (what the model may not control):
* student_id is never chosen by the model: it is removed from the model's view and always set
  to the authenticated student. A student_id sent by the model is overwritten.
* profile_extraction always runs with save=false; saving goes through the backend.
* confirm_application_action is not offered to the model. Confirmation codes returned by
  update_application_status are removed from what the model sees and kept server-side until the
  student presses Approve in the app.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import uuid
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any

from langchain_core.tools import StructuredTool
from mcp import Client
from mcp.client.stdio import StdioServerParameters

from .config import AgentSettings
from .tool_validation import ValidationOutcome, llm_view, validate_arguments

log = logging.getLogger("studyqa.mcp")


@dataclass(frozen=True)
class ToolPolicy:
    inject_student: bool = False          # set student_id from the authenticated session
    fill_student: bool = False            # the same, but the tool also works without a student
    hidden: frozenset[str] = frozenset()   # arguments the model never sees
    pinned: dict = field(default_factory=dict)  # arguments forced to fixed values
    exposed: bool = True                   # offered to the model at all


_STUDENT = frozenset({"student_id"})
POLICIES: dict[str, ToolPolicy] = {
    "program_search": ToolPolicy(fill_student=True, hidden=_STUDENT),   # fees can depend on the saved nationality
    "get_program_details": ToolPolicy(),
    # Not offered to the model: chat saves go through save_student_information (backend-validated);
    # profile_extraction stays a working MCP tool for other clients and the backend.
    "profile_extraction": ToolPolicy(hidden=frozenset({"student_id", "save", "clear_fields"}), pinned={"save": False},
                                     exposed=False),
    "eligibility": ToolPolicy(inject_student=True, hidden=_STUDENT),
    "application_readiness": ToolPolicy(inject_student=True, hidden=_STUDENT),
    "program_comparison": ToolPolicy(inject_student=True, hidden=_STUDENT),
    "scholarship_search": ToolPolicy(),
    "read_document": ToolPolicy(),
    "scholarship_match": ToolPolicy(inject_student=True, hidden=_STUDENT),
    "create_application": ToolPolicy(inject_student=True, hidden=_STUDENT),
    "get_application_status": ToolPolicy(inject_student=True, hidden=_STUDENT),
    "update_application_status": ToolPolicy(inject_student=True, hidden=frozenset({"student_id", "actor"})),
    "cancel_application_action": ToolPolicy(inject_student=True, hidden=_STUDENT),
    "manage_application_documents": ToolPolicy(inject_student=True, hidden=_STUDENT),
    "get_application_deadlines": ToolPolicy(inject_student=True, hidden=_STUDENT),
    "confirm_application_action": ToolPolicy(inject_student=True, hidden=_STUDENT, exposed=False),
}
# Deny by default: a newly registered MCP tool stays invisible to the model until it is listed above.
DEFAULT_POLICY = ToolPolicy(exposed=False)


def model_description(text: str) -> str:
    """The description as the model sees it: the MCP description without its ARGUMENTS block
    (the schema already describes every argument) and RETURNS line (the model reads the actual
    result). Keeps purpose, USE / DO NOT and INTERPRET. Generic: works for any discovered tool."""
    out, skipping = [], False
    for line in text.splitlines():
        head = line.lstrip()
        prefix = re.split(r"\b(?:ARGUMENTS|RETURNS):", line, maxsplit=1)
        if len(prefix) == 2:
            if prefix[0].strip():
                out.append(prefix[0].rstrip())
            skipping = True
            continue
        if skipping and (head.startswith("- ") or not head):
            continue
        skipping = False
        out.append(line)
    return "\n".join(out).strip()


class MCPUnavailable(RuntimeError):
    pass


@dataclass
class ToolCallResult:
    name: str
    arguments: dict
    ok: bool
    data: Any = None
    error: dict | None = None
    repairs: list[str] = field(default_factory=list)
    duration_ms: int = 0

    def for_llm(self) -> str:
        """Compact JSON for the model (URLs and bookkeeping fields removed to save context)."""
        if not self.ok:
            return json.dumps({"ok": False, "error": self.error}, ensure_ascii=False, separators=(",", ":"))
        data = compact_search(self.data) if self.name == "program_search" and isinstance(self.data, dict) else compact(self.data)
        if self.name == "application_readiness" and isinstance(data, dict):
            for original, program in zip(self.data.get("programs", []), data.get("programs", [])):
                if "items" in original:   # the page shows the wording and links; the model needs the outcome
                    program["items"] = [{k: i[k] for k in ("requirement", "status_text", "explanation", "source_url")} for i in original["items"]]
        if self.name == 'get_program_details' and isinstance(data, dict):
            for original, program in zip(self.data.get('programs', []), data.get('programs', [])):
                if original.get('program_url'):
                    program['official_url'] = original['program_url']
                for source, scholarship in zip(original.get('scholarship_opportunities') or [],
                                               program.get('scholarship_opportunities') or []):
                    if source.get('source_url'):
                        scholarship['official_url'] = source['source_url']
                # Keep structured values, uncertainty and citations while bounding model context.
                observations = []
                for observation in original.get('research_observations', [])[:2]:
                    records = []
                    for record in observation.get('records', [])[:12]:
                        fields = {}
                        for field, state in record['fields'].items():
                            sources = [e['url'] for c in state['candidates'] for e in c['evidence'] if e.get('url')]
                            fields[field] = {'value': state['value'], 'status': state['status'], 'sources': list(dict.fromkeys(sources))[:3]}
                        records.append({'section': record['section'], 'fields': fields})
                    observations.append({'verification_status': observation['verification_status'], 'research_status': observation['research_status'],
                                         'extracted_at': observation['extracted_at'], 'records': records})
                if observations:
                    program['research_observations'] = compact(observations)
        return json.dumps({"ok": True, "result": data}, ensure_ascii=False, default=str, separators=(",", ":"))

    def to_dict(self) -> dict:
        return {"name": self.name, "arguments": self.arguments, "ok": self.ok, "data": self.data,
                "error": self.error, "repairs": self.repairs, "duration_ms": self.duration_ms}


_DROP_KEYS = {"program_url", "source_url", "website", "last_verified_at", "language_raw", "tuition_period", "research_observations",
              "created_at", "updated_at", "university_id", "confirmation_code", "confirmation_code_note",
              "document_id", "verified_at", "submitted_at"}


def compact_search(data: dict) -> dict:
    programs = data.get("programs", [])
    fields = ("program_id", "name", "field", "degree_level", "languages", "duration_months",
              "tuition_text", "application_deadline", "research_available", "availability_status")
    rows = [
        compact({**{k: p.get(k) for k in fields}, "university": {
            k: p.get("university", {}).get(k) for k in ("name", "country", "city")}})
        for p in programs[:10]
    ]
    result = {k: v for k, v in data.items() if k != "programs"}
    result["programs"] = rows
    if len(programs) > len(rows):
        result["remaining_program_ids"] = [p["program_id"] for p in programs[len(rows):]]
        result["note"] = "Only the first 10 rows are shown to the model; use details for other IDs."
    return result


def compact(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: compact(v) for k, v in obj.items() if k not in _DROP_KEYS and v not in (None, [], {})}
    if isinstance(obj, list):
        return [compact(v) for v in obj]
    if isinstance(obj, str) and len(obj) > 1500:
        return obj[:1500] + " ...(shortened)"
    return obj


class PendingConfirmations:
    """Confirmation codes for prepared sensitive actions, held by the backend, never by the model."""

    def __init__(self):
        self._codes: dict[str, tuple[int, str, float]] = {}

    def put(self, action_id: str, student_id: int, code: str, ttl_s: float = 900) -> None:
        self._codes[action_id] = (student_id, code, time.monotonic() + ttl_s)

    def pop(self, action_id: str, student_id: int) -> str | None:
        item = self._codes.get(action_id)
        if not item or item[0] != student_id:
            return None
        if item[2] < time.monotonic():
            self._codes.pop(action_id, None)
            return None
        self._codes.pop(action_id, None)
        return item[1]


class HeldCalls:
    """Complete tool calls that wait for the student's approval ("ask me first"). Lost on restart, like the codes."""

    def __init__(self):
        self._calls: dict[str, tuple[int, str, dict, float]] = {}

    def put(self, student_id: int, name: str, arguments: dict, ttl_s: float = 900) -> str:
        action_id = "held-" + uuid.uuid4().hex
        self._calls[action_id] = (student_id, name, arguments, time.monotonic() + ttl_s)
        return action_id

    def pop(self, action_id: str, student_id: int) -> tuple[str, dict] | None:
        item = self._calls.get(action_id)
        if not item or item[0] != student_id:
            return None
        del self._calls[action_id]
        return None if item[3] < time.monotonic() else (item[1], item[2])


class MCPToolbox:
    def __init__(self, settings: AgentSettings | None = None):
        self.settings = settings or AgentSettings()
        self._stack: AsyncExitStack | None = None
        self._client: Client | None = None
        self._lock = asyncio.Lock()
        self.tools: dict[str, Any] = {}          # name -> mcp Tool definition (original schema)
        self.pending = PendingConfirmations()
        self.held = HeldCalls()
        self.server_name: str | None = None

    # ------------------------------------------------------------------ lifecycle
    async def connect(self) -> None:
        async with self._lock:
            await self._close_unlocked()
            env = {**os.environ, "CONFIRMATION_CODE_DELIVERY": "response"}  # code goes to the backend, not the model
            for secret in ("LLM_API_KEY", "SECRET_KEY"):     # the tool server never needs these
                env[secret] = ""
            if restricted := os.getenv("MCP_DATABASE_URL"):  # least-privilege database role for tools
                env["DATABASE_URL"] = restricted
            params = StdioServerParameters(command=self.settings.mcp_command, args=self.settings.mcp_args,
                                           cwd=str(self.settings.mcp_cwd), env=env)
            stack = AsyncExitStack()
            try:
                client = await asyncio.wait_for(stack.enter_async_context(Client(params)), timeout=30)
                listed = await asyncio.wait_for(client.list_tools(), timeout=30)
            except asyncio.CancelledError:
                await stack.aclose()
                raise
            except Exception as exc:
                await stack.aclose()
                raise MCPUnavailable(f"Could not start or reach the MCP server ({type(exc).__name__}).") from None
            self._stack, self._client = stack, client
            self.tools = {t.name: t for t in listed.tools}
            self.server_name = client.server_info.name if client.server_info else None
            log.info("MCP connected: %s, %d tools", self.server_name, len(self.tools))

    async def close(self) -> None:
        async with self._lock:
            await self._close_unlocked()

    async def _close_unlocked(self) -> None:
        if self._stack is not None:
            try:
                await self._stack.aclose()
            except Exception:  # closing a dead subprocess must not crash shutdown
                log.warning("error while closing MCP client", exc_info=True)
        self._stack, self._client = None, None

    @property
    def connected(self) -> bool:
        return self._client is not None

    # ------------------------------------------------------------------ catalogue
    def policy(self, name: str) -> ToolPolicy:
        return POLICIES.get(name, DEFAULT_POLICY)

    def exposed_tools(self) -> list[str]:
        return [n for n in self.tools if self.policy(n).exposed]

    def is_read_only(self, name: str) -> bool:
        annotations = getattr(self.tools.get(name), "annotations", None)
        return bool(annotations and annotations.read_only_hint)

    def model_schema(self, name: str) -> dict:
        return llm_view(self.tools[name].input_schema, set(self.policy(name).hidden))

    def langchain_tools(self) -> list[StructuredTool]:
        """LangChain tool interfaces for binding to the chat model. Execution happens in the
        graph's tool node (which knows the authenticated student), not through these objects."""
        out = []
        for name in self.exposed_tools():
            async def _blocked(**_: Any) -> str:
                raise RuntimeError("MCP tools are executed by the StudyQA tool node")
            out.append(StructuredTool.from_function(coroutine=_blocked, name=name, description=model_description(self.tools[name].description or ""),
                                                    args_schema=self.model_schema(name)))
        return out

    # ------------------------------------------------------------------ execution
    def prepare(self, name: str, raw_args: Any, student_id: int | None) -> ValidationOutcome:
        tool = self.tools[name]
        pol = self.policy(name)
        args = dict(raw_args) if isinstance(raw_args, dict) else raw_args
        if isinstance(args, dict):
            for hidden in pol.hidden:          # the model may not set server-controlled values
                args.pop(hidden, None)
        outcome = validate_arguments(args, {**tool.input_schema,
                                            "required": [r for r in tool.input_schema.get("required", []) if r not in pol.hidden]})
        outcome.arguments.update(pol.pinned)
        if pol.inject_student:
            if student_id is None:
                outcome.errors.append("this tool needs a logged-in student")
            elif not (name in {"eligibility", "scholarship_match"} and "profile" in outcome.arguments):
                outcome.arguments["student_id"] = student_id
        if pol.fill_student and student_id is not None:
            outcome.arguments["student_id"] = student_id
        return outcome

    async def call(self, name: str, raw_args: Any, student_id: int | None, *, from_model: bool = True) -> ToolCallResult:
        start = time.monotonic()
        if name not in self.tools or (from_model and not self.policy(name).exposed):
            return ToolCallResult(name, raw_args if isinstance(raw_args, dict) else {}, False,
                                  error={"code": "unknown_tool", "message": f"No tool named '{name}'. Available: {', '.join(self.exposed_tools())}"})
        outcome = self.prepare(name, raw_args, student_id)
        if not outcome.ok:
            return ToolCallResult(name, outcome.arguments, False, repairs=outcome.repairs,
                                  error={"code": "invalid_arguments", "message": "Fix the arguments and call the tool again.",
                                         "details": outcome.errors})
        result = await self._call_with_retry(name, outcome.arguments)
        result.repairs = outcome.repairs
        result.duration_ms = int((time.monotonic() - start) * 1000)
        if result.ok and name == "update_application_status" and isinstance(result.data, dict):
            code = result.data.pop("confirmation_code", None)
            result.data.pop("confirmation_code_note", None)
            if code and student_id is not None:
                self.pending.put(result.data["action_id"], student_id, code)
                result.data["next_step"] = ("Nothing has changed yet. The student must press Approve in the app to "
                                            "execute this change, or ask to cancel it.")
        return result

    async def _call_with_retry(self, name: str, args: dict) -> ToolCallResult:
        for attempt in (1, 2):
            if self._client is None:
                try:
                    await self.connect()
                except MCPUnavailable as exc:
                    return ToolCallResult(name, args, False, error={"code": "mcp_unavailable", "message": str(exc)})
            try:
                r = await asyncio.wait_for(self._client.call_tool(name, args), timeout=self.settings.tool_timeout_s)
            except asyncio.TimeoutError:
                message = f"The tool did not answer within {self.settings.tool_timeout_s:g}s."
                if not self.is_read_only(name):
                    message += " Check the status before retrying the change."
                return ToolCallResult(name, args, False, error={"code": "tool_timeout",
                                                                 "message": message})
            except Exception as exc:  # broken pipe / server died: reconnect once
                log.warning("MCP call %s failed (%s), attempt %d", name, type(exc).__name__, attempt)
                await self.close()
                if not self.is_read_only(name):
                    return ToolCallResult(name, args, False, error={"code": "mcp_unavailable",
                                                                     "message": "The connection was lost. Check the status before retrying the change."})
                if attempt == 2:
                    return ToolCallResult(name, args, False, error={"code": "mcp_unavailable",
                                                                     "message": "The academic tools server is not reachable."})
                continue
            if r.is_error:
                text = r.content[0].text if r.content else ""
                _, _, tail = text.partition(": ")
                try:
                    err = json.loads(tail)
                except (json.JSONDecodeError, ValueError):
                    err = {"code": "invalid_input" if "validation error" in text else "tool_error", "message": text[:600]}
                return ToolCallResult(name, args, False, error=err)
            return ToolCallResult(name, args, True, data=r.structured_content)
        return ToolCallResult(name, args, False, error={"code": "mcp_unavailable", "message": "unreachable"})
