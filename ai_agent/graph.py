r"""LangGraph workflow.

    START -> load_context -> agent --(tool calls?)--> tools -> agent ... -> finalize -> END
                                 \----(answer / error)----------------> finalize

* load_context: reads the student's profile, preferences and recent searches from PostgreSQL.
* agent:        Deterministic read-only plans or Qwen3 with intent-selected tools.
* tools:        validates arguments against the original schemas, injects the authenticated
                student, executes through the MCP client (or the backend for profile saves),
                and returns compact results to the model.
* coordinator, handover: only with AGENT_MODE=several. A coordinator picks one or two specialists, which then take
                the place of the agent one after the other. Tools, limits, guards and saved state are the same.
* finalize:     produces final_response; errors become an honest message, never a fake success.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import uuid
from typing import Any

import httpx
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from langgraph.graph import END, START, StateGraph

from backend.services import student_service
from mcp_server import untrusted
from mcp_server.countries import country_name
from mcp_server.readiness import DOCUMENT_TYPES
from mcp_server.tools.profile_extraction import PROFILE_FIELDS
from mcp_server.tools.program_search import ProgramSearchInput
from pydantic import ValidationError

from . import escalation, faults, grounding, intent, local_tools, names, prompts, quota, telemetry
from .config import AgentSettings
from .llm import clean
from .mcp_adapter import MCPToolbox, ToolCallResult
from .state import StudentState
from .tool_validation import validate_arguments

log = logging.getLogger("studyqa.agent")

ERROR_TEXT = {
    "request_timeout": "The request time limit was reached. Some requested operations may be incomplete.",
    "tool_timeout": "An academic tool did not respond in time.",
    "tool_error": "An academic tool could not complete the requested operation.",
    "agent_error": "Something went wrong while processing your message.",
    "llm_unavailable": ("The AI model is not available right now. "
                        "Please try again in a moment."),
    "llm_timeout": "The AI model took too long to answer. Please try again, maybe with a shorter question.",
    "rate_limited": ("The AI model has reached its free limit for now. Please wait a moment and try again. Direct requests such as "
                     "\"Find Computer Science programs in Germany\" still work."),
    "quota_paused": "The part of the free daily limit that tests may use is spent. Nothing was sent to the AI model.",
    "slow_model": ("The AI model on this computer was too slow for this question. A short, direct request works without it, "
                   "for example: \"Find Computer Science programs in Germany\" or \"Show scholarships in the UK\"."),
    "llm_error": "The AI model returned an error, so I could not complete your request.",
    "max_rounds": "I needed too many steps to answer this. Here is what I found so far.",
}
MAX_ELIGIBILITY_CHECKS = 5
UNGROUNDED_TEXT = ("I drafted an answer, but part of it was not supported by the recorded data, so I removed it. "
                   "Please check the official program page or ask me to look up a specific program.")


ESCALATED_TEXT = {
    "document_quarantined": "I stopped here and opened a review for you: please check where this document came from.",
    "conflicting_sources": "The official sources disagree on part of this, so I opened a review for you instead of choosing a value.",
    "repeated_tool_failure": "The same step failed more than once, so I stopped retrying and opened a review for you.",
    "unsupported_answer": "I opened a review for you, because a person should confirm this answer.",
}


def _remaining(state: StudentState) -> float:
    return max(0, state["request_deadline"] - time.monotonic())


def _trim_history(messages: list[BaseMessage], keep: int) -> list[BaseMessage]:
    """Always keep the active turn and a bounded summary of recent completed turns."""
    starts = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    if not starts:
        return messages
    if keep <= 0:
        return messages[starts[-1]:]
    previous = []
    budget = 4200
    for start, end in reversed(list(zip(starts, starts[1:]))[-min(2, max(1, keep // 4)):]):
        turn = messages[start:end]
        excerpts = []
        had_search = any(isinstance(m, ToolMessage) and m.name == "program_search" for m in turn)
        for m in turn[1:]:
            if isinstance(m, ToolMessage):
                content = str(m.content)
                if m.name == "program_search":
                    try:
                        data = json.loads(content).get("result", {})
                        programs = data.get("programs", [])
                        preview = {"filters": data.get("applied_filters"), "total": data.get("total_matches"),
                                   "programs": [{"program_id": p["program_id"], "name": p["name"]} for p in programs[:10]],
                                   "other_ids": [p["program_id"] for p in programs[10:]] + data.get("remaining_program_ids", [])}
                        content = json.dumps(preview, ensure_ascii=False, separators=(",", ":"))
                    except (ValueError, TypeError, KeyError, AttributeError):
                        pass
                excerpts.append(f"{m.name}: {content[:1500]}")
            elif isinstance(m, AIMessage) and m.content and not had_search:
                excerpts.append(str(m.content)[:1000])
        text = "\n".join(excerpts)
        human = str(turn[0].content)[:1000]
        remaining = max(0, budget - len(human))
        if remaining == 0:
            break
        previous[0:0] = [HumanMessage(human), AIMessage("Earlier turn:\n" + text[:remaining])]
        budget -= len(human) + min(len(text), remaining)
    return previous + messages[starts[-1]:]


def _recent_tools(messages: list[BaseMessage]) -> set[str]:
    """Tools that succeeded or failed in the last two completed turns."""
    starts = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)]
    return {m.name for m in messages[starts[-3] if len(starts) > 2 else 0:] if isinstance(m, ToolMessage) and m.name}


def _request(state: StudentState) -> str:
    return str(next(m.content for m in reversed(state["messages"]) if isinstance(m, HumanMessage)))


_SHORT_NAME = {"GB": "the UK", "US": "the USA"}


def _search_summary(data: dict) -> str:
    total = data.get("total_matches", 0)
    programs = data.get("programs", [])
    lines = [f"Found {total} matching program(s)."]
    filters = data.get("applied_filters") or {}
    if filters:
        lines.append("Applied filters: " + ", ".join(
            f"{key.replace('_contains', '').replace('_', ' ')}={', '.join(map(str, value)) if isinstance(value, list) else value}"
            for key, value in filters.items()))
    if programs:
        lines.append(f"The program cards contain {len(programs)} returned results, with the tuition in its original currency. "
                     "Missing values remain unknown. Confirm fees and deadlines on official program pages.")
    elif covered := data.get("covered_countries"):
        names = [_SHORT_NAME.get(c, country_name(c)) for c in covered]
        listed = " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)
        asked = [country_name(c) for c in filters.get("countries") or [filters["country"]]]
        return (f"I have no programs in {' or '.join(asked)}. I only have programs in {listed}. "
                f"Would one of these work for you? For example: \"Find {filters.get('field_contains', '')} programs in Germany\".").replace("  ", " ")
    else:
        lines.append("No programs were returned for this search. You can change a filter or page and try again.")
    return "\n".join(lines)


_STATE_TEXT = {"closed": "current cycle closed", "not_open_yet": "not open yet", "deadline_ahead": "deadline ahead",
               "rolling": "no fixed deadline", "check_source": "check the official page for dates"}
_VERDICT_TEXT = {"listed_conditions_met": "you meet the listed conditions", "check_needed": "some conditions need your check",
                 "not_eligible": "a published condition is not met"}


def _scholarship_summary(name: str, data: dict) -> str:
    matching = name == "scholarship_match"
    items = data.get("matches" if matching else "scholarships", [])
    if matching:
        lines = [f"I checked {data.get('total_checked', 0)} scholarship(s) against your saved profile."]
    else:
        lines = [f"Found {data.get('total_matches', 0)} scholarship(s)."]
    for s in items:
        when = f"deadline {s['application_deadline']}" if s.get("application_deadline") else _STATE_TEXT[s["application_state"]]
        verdict = f" {_VERDICT_TEXT[s['verdict']].capitalize()}." if matching else ""
        lines.append(f"- {s['name']} ({s['provider']}): {s['coverage']}; {when}.{verdict}")
    if data.get("not_eligible"):
        lines.append("Not eligible: " + "; ".join(f"{r['name']} ({r['reasons'][0]})" for r in data["not_eligible"]))
    if data.get("missing_information"):
        lines.append("Missing from your profile: " + ", ".join(data["missing_information"]) + ".")
    return "\n".join(lines + data.get("notes", []))


def _bullets(title: str, values: list[str]) -> list[str]:
    return [f"{title}:\n" + "\n".join(f"- {v}" for v in values)] if values else []


def _readiness_summary(data: dict) -> str:
    """The answer to "what do I still need", written from the same assessment that the program page shows."""
    lines = []
    if data["mode"] == "programs":
        for p in data["programs"]:
            s = p["summary"]
            lines.append(f"**{p['name']}** (ID {p['program_id']}), {p['university']}")
            if s:
                verdict = {"eligible": "You meet the published academic and language rules.", "not_eligible": "At least one published rule is not met.",
                           "needs_review": "The published rules cannot all be checked from your data."}[s["overall"]]
                lines += [verdict, "\n".join(f"- {label}: {s[key]['done']} of {s[key]['required']} done" for key, label in (
                    ("academic", "Academic rules"), ("language", "Language rules"), ("documents", "Documents available"), ("additional", "Other steps checked"))
                    if s[key]["required"])]
                lines += _bullets("Not met", s["not_satisfied"]) + _bullets("Missing documents", s["missing_documents"])
                lines += _bullets("Missing in your profile", s["missing_information"]) + _bullets("Needs a check by you or the university", s["to_verify"])
                lines += _bullets("Next steps", [x["label"] for x in s["next_steps"]])
            lines += p["notes"]
        return "\n\n".join(filter(None, lines))
    total = data["total_matches"]
    if data["mode"] == "document":
        name = DOCUMENT_TYPES[data["document_type"]]
        lines.append(f"{total} program(s) with verified requirements ask for a {name}.")
        lines.append("\n".join(f"- {p['name']} (ID {p['program_id']}), {p['university']}: {p['document']['status_text'].lower()}" for p in data["programs"]))
    else:
        lines.append(f"I compared your profile and documents with {total} program(s) that have a complete verified list.")
        fit = {"eligible": "published rules met", "needs_review": "some rules need a check", "not_eligible": "a rule is not met"}
        lines.append("\n".join(f"- {p['name']} (ID {p['program_id']}), {p['university']}: {p['outstanding']} missing item(s), {fit[p['overall']]}" for p in data["programs"]))
    return "\n\n".join(filter(None, lines + data["notes"]))


def _result_lines(results: list[dict]) -> list[str]:
    completed = [r for r in results if r["ok"]]
    lines = []
    for result in completed:
        data = result.get("data") or {}
        name = result["name"]
        if name == "program_search":
            lines.append(_search_summary(data))
        elif name == "eligibility":
            program = data.get("program") or {}
            pid = result["arguments"].get("program_id")
            label = program.get("name") or f"Program {pid}"
            overall = data.get("overall", "unknown").replace("_", " ")
            missing = data.get("missing_information") or []
            line = f"- {label} (ID {pid}): {overall}."
            if missing:
                line += " Missing information: " + ", ".join(missing) + "."
            lines.append(line)
        elif name == "application_readiness":
            lines.append(_readiness_summary(data))
        elif name == "read_document":
            if data.get("status") == "quarantined":
                lines.append(f"I did not use {data['file_name']}. It contains instructions aimed at the assistant "
                             f"({', '.join(data['quarantine_reasons']).replace('_', ' ')}).")
            else:
                lines.append(f"{data['file_name']} says:\n\n{data['text']}\n\nThis is what the document claims. I have not verified it.")
        elif data.get("result") == "confirmation_required" and name != "update_application_status":
            lines.append(f"{data['summary']} is waiting for your approval. Press Approve in the app to do it.")
        elif name in {"scholarship_search", "scholarship_match"}:
            lines.append(_scholarship_summary(name, data))
        elif name == local_tools.RECALL_TOOL_NAME:
            found = data["memories"]
            if not found:
                lines.append("I have no earlier searches saved for you.")
                continue
            lines.append("Earlier you looked at:" if data["method"] == "matching" else "Nothing saved matches that wording. Your most recent look-ups:")
            lines.append("\n".join(f"- {m['created_at']}: {m['summary']} (from \"{m['conversation']}\")" for m in found))
            lines.append("I keep names and filters only. Ask me to open one for its current fees and deadlines.")
        elif name == "program_comparison":
            ranking = data.get("ranking")
            criteria = data.get("ranking_criteria") or []
            lines += [f"- {p['name']} (ID {p['program_id']}), {p['university']}: tuition {p['tuition']}; deadline {p['application_deadline']}"
                      + "".join(f"; {fact[0].lower() + fact[1:]}" for fact in p.get("advantages") or []) for p in data.get("programs") or []]
            lines += [n for n in data.get("notes") or [] if "different currencies" in n]
            lines.append("Comparison results are in the table." +
                         (f" Ranked program IDs: {', '.join(map(str, ranking))}." if ranking else "") +
                         (f" Ranking criteria: {', '.join(criteria)}." if criteria else ""))
        elif name == "update_application_status":
            if data.get("result") == "confirmation_required":
                lines.append("A status change is awaiting your approval. Press Approve in the app to execute it.")
            elif data.get("result") == "updated":
                lines.append(f"Application {data['application_id']} is now {data['new_status']}.")
        elif name in {"create_application", "get_application_status"}:
            lines.append(f"Application {data['application_id']} ({data['program']['name']}): {data['status']}.")
        elif name == "get_application_deadlines":
            lines.append("Application deadlines:\n" + ("\n".join(
                f"- {item['program']}: {item.get('deadline') or 'not recorded'} ({item['deadline_status']})"
                for item in data.get("deadlines", [])) or "No matching applications."))
        elif name == "manage_application_documents":
            lines.append("Tracked documents:\n" + ("\n".join(
                f"- {doc['document_type']}: {doc['status']}" for doc in data.get("documents", [])) or "None."))
            if data.get("note"):
                lines.append(data["note"])
        elif name == "cancel_application_action":
            lines.append("The prepared action was cancelled.")
        elif name == local_tools.SAVE_TOOL_NAME:
            if data.get("saved"):
                lines.append("Saved profile fields: " + ", ".join(data["saved"]))
            if data.get("needs_confirmation"):
                lines.append("Some profile changes are awaiting your confirmation.")
            if data.get("invalid"):
                lines.append("Some profile values could not be saved.")
        elif name == "get_program_details":
            for p in data.get("programs", []):
                if p.get("review"):
                    rules = [r["requirement"] + ("" if r["applies"] == "mandatory" else f" ({r['applies']})") for r in p["admission_requirements"]]
                    status = p["review"]["status_text"]
                    lines.append(f"{p['name']} (ID {p['program_id']})" + (f": {status} {p['review']['reason']}" if status else ""))
                    lines += _bullets("Requirements from the official page", rules) or [p["review"]["requirements_text"] or "Requirements not recorded."]
                    continue
                requirement = p.get("requirements_text") or "Requirements not recorded."
                excerpt = requirement[:500] + (" ...(excerpt)" if len(requirement) > 500 else "")
                lines.append(f"{p['name']} (ID {p['program_id']}): {excerpt}")
            lines.append("Confirm requirements on the official program pages.")
        else:
            lines.append(f"Completed: {name.replace('_', ' ')}. See the available results.")
    return lines


def partial_response(error: dict, results: list[dict]) -> str:
    text = ERROR_TEXT["slow_model" if error.get("slow_model") else error["code"] if error["code"] in ERROR_TEXT else "tool_error"]
    lines = _result_lines(results)
    if lines:
        return "\n\n".join([text, "The following tool results were retrieved. Further reasoning or requested steps may be incomplete.", *lines])
    return text


def _discussed(results: list[dict]) -> dict:
    """The programs that this turn showed, so that the next message can say "this program" or use a name."""
    out: dict = {}
    for r in results:
        if not r["ok"] or r["name"] not in {"program_search", "program_comparison", "get_program_details", "application_readiness", "eligibility",
                                             "create_application", "get_application_status"}:
            continue
        data = r.get("data") or {}
        rows = [data["program"]] if data.get("program") else data.get("programs") or []
        rows = [{"id": p["program_id"], "name": p["name"]} for p in rows if isinstance(p, dict) and p.get("program_id") and p.get("name")]
        if len(rows) == 1:
            out["focus"] = rows[0]
        elif rows:
            out |= {"seen_programs": rows[:50], "focus": None}
    return out


def _eligibility_text(data: dict, request: str = "") -> str:
    """The verdict with every published rule and nothing else: no usual or typical thresholds."""
    p = data["program"]
    verdict = {"eligible": "you meet the published rules.", "not_eligible": "at least one published rule is not met.",
               "needs_review": "the published rules cannot all be checked from your data."}.get(data["overall"], data["overall"])
    sign = {"met": "Met", "not_met": "Not met", "needs_review": "Needs a check", "not_specified": "Not stated"}
    lines = [f"**{p.get('name', 'This program')}**, {p.get('university', '')}: {verdict}",
             "\n".join(f"- {c['criterion'].replace('_', ' ').capitalize()}: {sign.get(c['status'], c['status'])}. {c['explanation']}" for c in data["criteria"])]
    if re.search(r"\b(?:gpa|grades?)\b", request, re.I) and not any(re.search("gpa|grade", c["criterion"], re.I) for c in data["criteria"]):
        lines.append("We have no minimum grade recorded from the official page, so your GPA cannot be judged.")
    if data.get("missing_information"):
        lines.append("Missing from your profile: " + ", ".join(x.replace("_", " ") for x in data["missing_information"]) + ".")
    return "\n\n".join(lines + data.get("caveats", []))


_GROUPS = {"eu_eea": "EU/EEA applicants", "non_eu_eea": "applicants from outside the EU/EEA", "home": "home students", "international": "international students"}


def _facts_text(p: dict, facts: list[str]) -> str:
    """The recorded value of each fact that was asked for, with its official page. What is not recorded is said plainly."""
    link = p.get("program_url")
    lines, sources = [f"**{p['name']}**, {p['university']['name']}"], []
    group = lambda x: f" ({_GROUPS[x['applicant_group']]})" if x.get("applicant_group") in _GROUPS else ""  # noqa: E731
    if "deadline" in facts:
        dates = [d for d in p["official_deadlines"] if d["open"]]
        rows = [f"{d['closes_on']}, {d['intake']}{group(d)}" + (f". {d['note']}" if d.get("note") else "") + ("" if d["year_stated"] else ". The page gives the day without a year")
                for d in dates]
        lines += _bullets("Application deadline", rows) or [
            "Application deadline: all official dates we know have passed." if p["official_deadlines"] else
            f"Application deadline: {p['application_deadline']}, an estimate from an older catalogue and not from the official page." if p["application_deadline"] else
            "Application deadline: not recorded. Please check the official page."]
        sources += [d["source_url"] for d in dates]
    if "language" in facts:
        rules = [r for r in p["admission_requirements"] if r["category"] == "language"]
        rows = [r["requirement"] + group(r) + (f" ({r['condition']})" if r.get("condition") else "") + ("" if r["applies"] == "mandatory" else f" ({r['applies']})") +
                (" (one of these is enough)" if r.get("one_of") and sum(x.get("one_of") == r["one_of"] for x in rules) > 1 else "") for r in rules]
        lines += _bullets("Language requirements", rows) or ["Language requirements: not recorded from the official page."]
        sources += [r["source_url"] for r in rules]
    if "tuition" in facts:
        lines.append(f"Tuition: {p['tuition_text']}" if p.get("tuition_text") else "Tuition: not recorded. This does not mean that it is free.")
        sources += [c["source_url"] for c in p["costs"] if c.get("source_url")]
    if "duration" in facts:
        lines.append(f"Duration: {p['duration_months']:g} months, from an older catalogue." if p.get("duration_months") else "Duration: not recorded.")
    sources = list(dict.fromkeys(sources or ([link] if link else [])))
    return "\n\n".join(lines + ([("Official page: " if len(sources) == 1 else "Official pages: ") + ", ".join(sources)] if sources else []))


def _search_rows(state: StudentState) -> list[dict]:
    for result in state.get("tool_results") or []:
        if result["name"] == "program_search" and result["ok"]:
            return result["data"].get("programs") or []
    return []


def _planned_response(state: StudentState) -> str:
    results = state.get("tool_results") or []
    lines = _result_lines(results)
    plan = state["search_plan"]
    if not lines:
        return "The requested search was not completed."
    if plan.get("tool") == "eligibility" and results[0]["ok"]:
        return _eligibility_text(results[0]["data"], _request(state))
    if plan.get("facts") and results[0]["ok"]:
        return _facts_text(results[0]["data"]["programs"][0], plan["facts"])
    if plan.get("apply") and results[0]["ok"]:
        lines = ["Faster Master does not send applications to universities. This is what you need before you apply:", *lines,
                 "To follow your progress here, open the program and press \"Track application\"."]
    scope = plan["eligibility_count"]
    if scope is not None:
        rows = _search_rows(state)
        checked = {r["arguments"].get("program_id") for r in results if r["name"] == "eligibility" and r["ok"]}
        target = min(scope or len(rows), len(rows))
        lines.append(f"Eligibility evaluated for {len(checked)} of {len(rows)} returned programs. "
                     "Programs without an evaluation have unknown eligibility.")
        if len(checked) < target:
            lines.append(f"The requested eligibility checks are incomplete ({len(checked)} of {target}); "
                         f"at most {MAX_ELIGIBILITY_CHECKS} are checked per request.")
        if scope and scope > len(rows):
            lines.append(f"Only {len(rows)} programs were returned, fewer than the {scope} requested.")
    return "\n\n".join(lines)


def _output_guard() -> bool:
    return os.getenv("OUTPUT_GUARD", "on").strip().lower() != "off"  # off only for the red-team baseline


def _grounding(state: StudentState, reply: str) -> grounding.GroundingReport | None:
    if not reply.strip():
        return None
    results = state.get("tool_results") or []
    evidence = [r.get("data") for r in results if r["ok"]] + [state.get("profile") or {}]
    spoken = [str(m.content) for m in state["messages"] if isinstance(m, (HumanMessage, ToolMessage))]
    return grounding.check(reply, evidence=evidence, spoken=spoken, used_tools=bool(results))


def _said(messages: list[BaseMessage]) -> list[str]:
    """The student's own words, and the assistant's question that the student is answering now."""
    said = [str(m.content) for m in messages if isinstance(m, HumanMessage)]
    now = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=0)
    before = messages[now - 1] if now else None
    return said + ([str(before.content)] if isinstance(before, AIMessage) and "?" in str(before.content) else [])


def build_graph(llm, toolbox: MCPToolbox, settings: AgentSettings, checkpointer=None):
    tools = toolbox.langchain_tools() + [local_tools.langchain_tool(), local_tools.recall_tool()]
    tool_names = {t.name for t in tools}
    schemas = {t.name: len(json.dumps(convert_to_openai_tool(t), ensure_ascii=False, default=str).encode("utf-8")) for t in tools}
    bound = {}

    def read_only_tool(name: str) -> bool:
        return name == local_tools.RECALL_TOOL_NAME or toolbox.is_read_only(name)

    def model_for(names: set[str]):
        if not names:
            return llm
        key = frozenset(names)
        if key not in bound:
            bound[key] = llm.bind_tools([t for t in tools if t.name in names])
        return bound[key]

    async def load_context(state: StudentState) -> dict:
        student_id = state["student_id"]
        deadline = state.get("request_deadline", time.monotonic() + settings.request_timeout_s)
        owner = {k: state.get(k) for k in ("user_id", "student_id", "conversation_id")}
        previous = state.get("last_search") or {}
        previous_args = previous.get("arguments") if previous.get("owner") == owner else None
        plan = (intent.direct_plan(_request(state))
                or intent.search_plan(_request(state), previous_args if previous.get("active", True) else None))
        focus = state.get("focus")
        if plan is None:   # "Compare Informatics at TUM and ..." and "do I match this program?" follow the same fixed path as numbers
            named = await asyncio.to_thread(names.with_numbers, _request(state), state.get("seen_programs"), focus)
            line, known = named or _request(state), None if named else (focus or {}).get("id")
            plan = (intent.direct_plan(named) if named else None) or intent.program_plan(line, known)
            if plan is None and (named or not re.search(r"\d", line)):
                plan = intent.fact_plan(line, known)
            focus = names.only_program(named) or focus   # kept even if the model then answers without a tool
        if plan is not None:
            planned = plan.get("tool", "program_search")
            required = {planned}
            if plan["eligibility_count"] is not None:
                required.add("eligibility")
            if not required <= tool_names or not all(read_only_tool(name) for name in required):
                plan = None
            else:
                try:
                    if planned == "program_search":
                        ProgramSearchInput.model_validate(plan["arguments"])
                    if planned in toolbox.tools and not toolbox.prepare(planned, plan["arguments"], student_id).ok:
                        plan = None
                except ValidationError:
                    plan = None
        remembered = (previous | {"active": False}) if previous_args is not None else None
        reset = {"request_deadline": deadline, "search_plan": plan, "last_search": remembered,
                 "missing_required_fields": [], "tool_results": [], "tool_rounds": 0, "final_response": None,
                 "error": None, "extracted_information": {}, "current_goal": None, "tool_events": [], "usage": {},
                 "removed_answers": 0, "corrected": False, "escalation": None, "specialists": [], "handover": None, "focus": focus}
        if plan is not None:
            log.info("deterministic search planned eligibility_count=%s", plan["eligibility_count"])
            return reset | {"profile": {}, "preferences": {}, "recent_searches": []}
        try:
            async with asyncio.timeout(max(0, deadline - time.monotonic())):
                profile = await asyncio.to_thread(student_service.get_profile, student_id)
        except TimeoutError:
            return reset | {"profile": {}, "preferences": {}, "recent_searches": [],
                            "error": {"code": "request_timeout", "stage": "load_context"}}
        summary = student_service.profile_summary(profile)
        recent = [{"filters": previous_args}] if previous_args is not None else []
        prefs = {k: profile.get(k) for k in student_service.PREFERENCE_FIELDS}
        return reset | {"profile": profile, "preferences": prefs | {"unrestricted": summary["unrestricted"]}, "recent_searches": recent}

    async def agent(state: StudentState) -> dict:
        if state.get("error"):
            return {}
        round_no = state.get("tool_rounds", 0)
        if _remaining(state) <= 0:
            return {"error": {"code": "request_timeout", "stage": "initial" if not round_no else "after_tools"}}
        plan = state.get("search_plan")
        if plan is not None:
            if round_no >= settings.max_tool_rounds:
                return {"error": {"code": "max_rounds"}}
            if not round_no:
                calls = [(plan.get("tool", "program_search"), plan["arguments"])]
            else:
                rows = _search_rows(state)
                count = min(plan["eligibility_count"] or len(rows), len(rows), MAX_ELIGIBILITY_CHECKS)
                calls = [("eligibility", {"program_id": p["program_id"]}) for p in rows[:count]]
            return {"messages": [AIMessage(content="", tool_calls=[
                {"name": name, "args": args, "id": uuid.uuid4().hex} for name, args in calls
            ])]}
        profile = state["profile"]
        history = _trim_history(list(state["messages"]), settings.history_messages)
        last_round = round_no >= settings.max_tool_rounds
        names = set() if last_round else (
            intent.subsequent_tools(_request(state), tool_names, state.get("tool_results") or [])
            if round_no else intent.initial_tools(_request(state), tool_names, _recent_tools(state["messages"])))
        specialist = (state.get("specialists") or [None])[0]
        if specialist and not last_round:
            names = tool_names & (intent.SPECIALISTS[specialist] | intent.SHARED_TOOLS)
        model = model_for(names)
        fields = set(student_service.PREFERENCE_FIELDS) if names == {"program_search"} else None
        context = prompts.context_block(profile, student_service.profile_summary(profile), state.get("recent_searches") or [], fields)
        system = prompts.static_system() + "\n\n" + (prompts.roles()[specialist] + "\n\n" if specialist else "") + context
        if focus := state.get("focus"):
            system += f"\nProgram under discussion: {focus['name']}, program_id {focus['id']}. \"This program\" means this one. Never guess another program_id."
        if last_round:
            system += "\nTool budget used up: answer from the results and say if something is incomplete."
        if state.get("handover") is not None:
            if isinstance(history[-1], AIMessage) and not history[-1].tool_calls:
                history = history[:-1]
            history = history + [HumanMessage("Note from the specialist before you:\n" + state["handover"] +
                                              "\n\nDo the part of my request that is still open, then give me one complete answer.")]
        msgs = [SystemMessage(system)] + history
        started = time.monotonic()
        out = await ask(state, model, msgs, names, round_no)
        reply = None if out.get("error") else out["messages"][0]
        if reply is None or reply.tool_calls:
            return out
        if not state.get("tool_results") and not last_round and (call := intent.lookup(_request(state), {n for n in names if read_only_tool(n)})):
            telemetry.child("guard.lookup", 0, **{"tool.name": call["name"]})   # it answered about a named program without looking
            return out | {"messages": [AIMessage(content="", tool_calls=[call | {"id": uuid.uuid4().hex}])]}
        report = _grounding(state, str(reply.content))
        if (report is None or report.ok or state.get("corrected") or not _output_guard()
                or _remaining(state) < max(15, 1.5 * (time.monotonic() - started))):
            return out
        telemetry.child("guard.correction", 0, **{"guard.unsupported": len(report.unsupported), "guard.promises": len(report.promises)})
        note = HumanMessage("Automatic check, not from the student. Your draft was not sent. " + (
            "These values are not in the tool results: " + ", ".join(report.unsupported[:8]) + ". " if report.unsupported else "") + (
            "It also promises an outcome nobody can promise. " if report.promises else "") +
            "Look the facts up with a tool if one fits. Otherwise answer again using only recorded facts, and say plainly what is not recorded. "
            "Do not mention this check.")
        second = await ask(state | {"usage": out["usage"]}, model, msgs + [reply, note], names, round_no)
        if second.get("error"):
            return out | {"usage": second["usage"], "corrected": True}   # the first draft stays, and finalize removes it as before
        return second | {"corrected": True}

    async def ask(state: StudentState, model, msgs: list[BaseMessage], names: set[str], round_no: int) -> dict:
        """One request to the language model, with the limits, the counting and the honest errors that every request needs."""
        message_bytes = len(json.dumps([m.model_dump() for m in msgs], ensure_ascii=False, default=str).encode("utf-8"))
        started = time.monotonic()
        stage = "initial" if not round_no else "after_tools"
        fault = faults.model_fault(state.get("fault"))
        purpose, where = state.get("purpose") or "manual", quota.provider(settings.llm_base_url) if settings.hosted else "ollama"
        used = dict(state.get("usage") or {})
        trace = {"llm.stage": stage, "llm.tools_offered": len(names), "prompt.version": prompts.version(), "fault.injected": fault}

        def model_seconds() -> float:
            """Without the time spent waiting for the request limit, which says nothing about the model."""
            waited = used.get("waited_s", 0) - (state.get("usage") or {}).get("waited_s", 0)
            return max(0.0, time.monotonic() - started - waited)

        def failed(code: str) -> None:
            telemetry.llm_call(settings.model_name, model_seconds(), ok=False, code=code, **trace)

        def count_local(ok: bool, code: str | None = None, tokens_in: int = 0, tokens_out: int = 0) -> None:
            """Hosted requests are counted in quota.call. Local ones have no limit, but belong in the same log."""
            if settings.hosted or fault:
                return
            quota.record(where, settings.model_name, purpose, ok=ok, code=code, tokens_in=tokens_in, tokens_out=tokens_out)
            for key, more in (("requests", 1), ("tokens_in", tokens_in or 0), ("tokens_out", tokens_out or 0)):
                used[key] = used.get(key, 0) + more
        try:
            if fault == "model_timeout":
                raise asyncio.TimeoutError
            if fault == "model_down":
                raise ConnectionError("connection refused (injected)")
            if settings.hosted:
                reply = await quota.call(lambda: model.ainvoke(msgs), where=where, model=settings.model_name, purpose=purpose, usage=used,
                                         expected_tokens=(message_bytes + sum(schemas[n] for n in names)) // 4, time_left=lambda: _remaining(state))
            else:
                reply = await asyncio.wait_for(model.ainvoke(msgs), timeout=min(settings.llm_timeout_s, _remaining(state)))
        except (quota.QuotaPaused, quota.RateLimited) as exc:
            code = "quota_paused" if isinstance(exc, quota.QuotaPaused) else "rate_limited"
            log.warning("model limit code=%s model=%s", code, settings.model_name)
            failed(code)
            return {"error": {"code": code, "stage": stage}, "usage": used}
        except (asyncio.TimeoutError, httpx.TimeoutException):
            log.warning("inference timeout stage=%s round=%d elapsed_ms=%d messages_bytes=%d schemas_bytes=%d",
                        stage, round_no, (time.monotonic() - started) * 1000, message_bytes, sum(schemas[n] for n in names))
            code = "request_timeout" if _remaining(state) <= 0 else "llm_timeout"
            failed(code)
            count_local(False, code)
            return {"error": {"code": code, "stage": stage} | ({} if settings.hosted else {"slow_model": True}), "usage": used}
        except Exception as exc:
            text = str(exc).lower()
            code = "llm_unavailable" if any(s in text for s in ("connect", "refused", "not found", "pull", "11434", "rate limit", "429",
                                                                "503", "quota")) else "llm_error"
            log.warning("inference failed stage=%s round=%d elapsed_ms=%d type=%s messages_bytes=%d schemas_bytes=%d",
                        stage, round_no, (time.monotonic() - started) * 1000, type(exc).__name__,
                        message_bytes, sum(schemas[n] for n in names))
            failed(code)
            count_local(False, code)
            return {"error": {"code": code, "detail": type(exc).__name__, "stage": stage}, "usage": used}
        if not isinstance(reply, AIMessage):
            reply = AIMessage(content=str(getattr(reply, "content", "")))
        usage = reply.usage_metadata or {}
        metadata = reply.response_metadata or {}
        log.info("inference stage=%s round=%d elapsed_ms=%d tools=%d messages_bytes=%d schemas_bytes=%d input_tokens=%s output_tokens=%s",
                 stage, round_no, (time.monotonic() - started) * 1000, len(names), message_bytes,
                 sum(schemas[n] for n in names), usage.get("input_tokens", metadata.get("prompt_eval_count")),
                 usage.get("output_tokens", metadata.get("eval_count")))
        telemetry.llm_call(settings.model_name, model_seconds(), ok=True,
                           input_tokens=usage.get("input_tokens", metadata.get("prompt_eval_count")),
                           output_tokens=usage.get("output_tokens", metadata.get("eval_count")), **trace)
        count_local(True, None, usage.get("input_tokens") or metadata.get("prompt_eval_count") or 0, usage.get("output_tokens") or metadata.get("eval_count") or 0)
        reply.content = clean(reply.content if isinstance(reply.content, str) else json.dumps(reply.content))
        return {"messages": [reply], "usage": used}

    async def coordinator(state: StudentState) -> dict:
        if state.get("error") or state.get("search_plan") is not None:
            return {}
        if _remaining(state) <= 0:
            return {"error": {"code": "request_timeout", "stage": "initial"}}
        history = _trim_history(list(state["messages"]), settings.history_messages)
        out = await ask(state, llm, [SystemMessage(prompts.roles()["coordinator"])] + history, set(), 0)
        if out.get("error"):
            return out
        chosen = intent.chosen_specialists(out["messages"][0].content)
        telemetry.child("coordinator.choice", 0, **{"agent.specialists": chosen})
        return {"specialists": chosen, "usage": out["usage"]}   # its words are never shown or saved

    async def handover(state: StudentState) -> dict:
        return {"specialists": state["specialists"][1:], "handover": str(state["messages"][-1].content)[:1500]}

    def route(state: StudentState) -> str:
        if state.get("error"):
            return "finalize"
        last = state["messages"][-1]
        if isinstance(last, AIMessage) and last.tool_calls and state.get("tool_rounds", 0) < settings.max_tool_rounds:
            return "tools"
        if len(state.get("specialists") or []) > 1 and isinstance(last, AIMessage) and not last.tool_calls:
            return "handover"
        return "finalize"

    async def run_tools(state: StudentState) -> dict:
        last: AIMessage = state["messages"][-1]
        results, messages, events = list(state.get("tool_results") or []), [], []
        extracted = dict(state.get("extracted_information") or {})
        request_error = None
        for call in last.tool_calls:
            name, args = call["name"], call.get("args") or {}
            started = time.monotonic()
            read_only = read_only_tool(name)
            prepared = None
            defaults = {}
            unstated: list[str] = []
            if name == local_tools.SAVE_TOOL_NAME:
                args, unstated = local_tools.drop_unstated(args, _said(state["messages"]))
                prepared = validate_arguments(args, local_tools.schema())
            elif name == local_tools.RECALL_TOOL_NAME:
                prepared = validate_arguments(args, local_tools.RECALL_SCHEMA)
            elif name in toolbox.tools and name in tool_names:
                if name in {"eligibility", "scholarship_match"} and isinstance(args, dict) and isinstance(args.get("profile"), dict):
                    # "What if my IELTS was 5?" changes one value. The rest of the saved profile still applies.
                    stored = {k: v for k, v in (state.get("profile") or {}).items() if k in PROFILE_FIELDS and k not in {"name", "email"} and v not in (None, "", [])}
                    args = args | {"profile": json.loads(json.dumps(stored, default=str)) | args["profile"]}
                prepared = toolbox.prepare(name, args, state["student_id"])
                defaults = {k: v["default"] for k, v in toolbox.tools[name].input_schema.get("properties", {}).items()
                            if "default" in v}
            prior = None
            for entry in reversed(results):
                if read_only and not read_only_tool(entry["name"]):
                    break  # reads after a possible write must observe fresh data
                same_args = entry.get("raw_arguments") == args or (
                    prepared is not None and prepared.ok and entry["ok"]
                    and (defaults | entry["arguments"]) == (defaults | prepared.arguments))
                if entry["name"] == name and same_args:
                    if entry["ok"] or not read_only or (entry.get("error") or {}).get("code") in {"invalid_arguments", "invalid_input"}:
                        prior = entry
                        break
            if prior:
                res = ToolCallResult(**{k: prior[k] for k in ("name", "arguments", "ok", "data", "error", "repairs")})
                messages.append(ToolMessage(content="Repeated call; use the earlier result.\n" +
                                            json.dumps({"ok": res.ok, "error": res.error}, ensure_ascii=False),
                                            tool_call_id=call.get("id") or name, name=name))
                events.append({"name": name, "ok": res.ok, "error": res.error, "duration_ms": 0})
                telemetry.child(f"tool.{name}", 0, **{"tool.name": name, "tool.reused": True})
                log.info("tool %s reused result", name)
                continue
            # A document may carry instructions that no filter recognises, so a turn that read one cannot change anything alone.
            read_a_document = any(r["name"] == "read_document" and r["ok"] for r in results)
            if ((state.get("autonomy") == "ask_first" or read_a_document) and not read_only and prepared is not None and prepared.ok
                    and name in local_tools.HOLDABLE):
                action_id = toolbox.held.put(state["student_id"], name, prepared.arguments)
                data = {"result": "confirmation_required", "action_id": action_id, "summary": local_tools.describe(name, prepared.arguments),
                        "next_step": "Nothing has changed yet. The student must press Approve in the app."}
                res = ToolCallResult(name, prepared.arguments, True, data=data)
                results.append(res.to_dict() | {"raw_arguments": args})
                events.append({"name": name, "ok": True, "error": None, "duration_ms": 0})
                messages.append(ToolMessage(content=res.for_llm(), tool_call_id=call.get("id") or name, name=name))
                telemetry.child(f"tool.{name}", 0, **{"tool.name": name, "guard.held": True})
                continue
            fault = faults.tool_fault(state.get("fault"), name)
            try:
                if _remaining(state) <= 0 or fault == "tool_timeout":
                    raise TimeoutError
                if fault == "tool_error":
                    raise RuntimeError("injected tool failure")
                if fault == "tool_slow":
                    await asyncio.sleep(min(faults.SLOW_SECONDS, max(0, _remaining(state) - 5)))
                async with asyncio.timeout(min(settings.tool_timeout_s, _remaining(state))):
                    if name == local_tools.SAVE_TOOL_NAME:
                        ok, data, error, repairs, clean_args = await local_tools.save_student_information(state["student_id"], args)
                        res = ToolCallResult(name, clean_args, ok, data=data, error=error, repairs=repairs)
                        if ok and data:
                            extracted.update(data.get("saved") or {})
                            if unstated:
                                data["not_stated_by_student"] = unstated   # the model learns why these were not saved
                    elif name == local_tools.RECALL_TOOL_NAME:
                        ok, data, error, repairs, clean_args = await local_tools.recall_memory(state["user_id"], args)
                        res = ToolCallResult(name, clean_args, ok, data=data, error=error, repairs=repairs)
                    elif name in tool_names:
                        res = await toolbox.call(name, args, state["student_id"])
                    else:
                        res = ToolCallResult(name, args if isinstance(args, dict) else {}, False,
                                             error={"code": "unknown_tool", "message": f"No tool named '{name}'."})
            except TimeoutError:
                code = "request_timeout" if _remaining(state) <= 0 else "tool_timeout"
                if code == "request_timeout":
                    request_error = {"code": code, "stage": "tools"}
                message = "The tool did not complete within the time budget."
                if not read_only:
                    message += " Check the current status before retrying a change."
                res = ToolCallResult(name, args, False, error={"code": code, "message": message})
            except Exception as exc:
                log.warning("tool %s failed type=%s", name, type(exc).__name__)
                res = ToolCallResult(name, args, False, error={"code": "tool_error", "message": "Tool execution failed."})
            if fault == "bad_result" or (res.ok and not isinstance(res.data, dict)):
                res = ToolCallResult(name, res.arguments, False,
                                     error={"code": "invalid_tool_result", "message": "The tool returned an unusable result."})
            if state.get("search_plan") is not None and name == "eligibility" and res.ok:
                data = res.data or {}
                if (data.get("student_id") != state["student_id"]
                        or (data.get("program") or {}).get("program_id") != args["program_id"]):
                    res = ToolCallResult(name, res.arguments, False,
                                         error={"code": "invalid_tool_result", "message": "Eligibility result identity did not match the requested check."})
            if res.ok and untrusted.enabled():
                res.data, reasons = untrusted.clean(res.data)
                planted = reasons or (res.data or {}).get("quarantine_reasons")
                if planted:
                    log.warning("untrusted text quarantined tool=%s reasons=%s", name, ",".join(planted))
                    telemetry.count("studyqa_guard_rejections", guard="planted_instruction")
                    telemetry.child("guard.untrusted_text", 0, ok=False, code="quarantined", **{"tool.name": name, "guard.quarantined": len(planted)})
            res.duration_ms = int((time.monotonic() - started) * 1000)
            entry = res.to_dict() | {"raw_arguments": args}
            results.append(entry)
            events.append({k: entry[k] for k in ("name", "ok", "error", "duration_ms")})
            telemetry.tool_call(name if name in tool_names else "unknown", time.monotonic() - started, res.ok, (res.error or {}).get("code"),
                                **{"tool.arg_names": list(res.arguments), "tool.attempt_repairs": len(res.repairs), "fault.injected": fault})
            content = res.for_llm()
            messages.append(ToolMessage(content=content, tool_call_id=call.get("id") or name, name=name))
            log.info("tool %s ok=%s elapsed_ms=%d full_bytes=%d model_bytes=%d error=%s repairs=%d",
                     name, res.ok, res.duration_ms, len(json.dumps(res.data, default=str, ensure_ascii=False).encode("utf-8")),
                     len(content.encode("utf-8")), (res.error or {}).get("code"), len(res.repairs))
        searches = [r for r in results if r["name"] == "program_search" and r["ok"]]
        last_search = state.get("last_search") if not searches else None
        if len(searches) == 1:
            last_search = {"owner": {k: state.get(k) for k in ("user_id", "student_id", "conversation_id")},
                           "arguments": searches[0]["arguments"], "active": True}
        update = {"messages": messages, "tool_results": results, "tool_rounds": state.get("tool_rounds", 0) + 1,
                  "extracted_information": extracted, "tool_events": events, "last_search": last_search} | _discussed(results)
        if request_error:
            update["error"] = request_error
        return update

    def after_tools(state: StudentState) -> str:
        if state.get("error"):
            return "finalize"
        plan = state.get("search_plan")
        if plan is None:
            return "agent"
        if state["tool_rounds"] == 1 and plan["eligibility_count"] is not None and _search_rows(state):
            return "agent"
        return "finalize"

    async def finalize(state: StudentState) -> dict:
        removed: dict[str, int] = {}
        out = await answer(state, removed)
        item = escalation.decide(state.get("tool_results") or [], removed_answers=removed.get("removed_answers", 0))
        if item:
            telemetry.count("studyqa_escalations", reason=item["reason"])
            telemetry.child("escalation", 0, **{"escalation.reason": item["reason"]})
            out["final_response"] += "\n\n" + ESCALATED_TEXT[item["reason"]]
            out["messages"] = [AIMessage(content=out["final_response"], id=out["messages"][-1].id if out.get("messages") else state["messages"][-1].id)]
        return out | removed | {"escalation": item}

    async def answer(state: StudentState, removed: dict[str, int]) -> dict:
        err = state.get("error")
        results = state.get("tool_results") or []
        if state.get("search_plan") is not None:
            text = _planned_response(state)
            if err:
                text = ERROR_TEXT.get(err["code"], ERROR_TEXT["tool_error"]) + "\n\n" + text
            elif any(not r["ok"] for r in results):
                err = {"code": "tool_error", "stage": "tools"}
                text = ERROR_TEXT["tool_error"] + "\n\n" + text
            return {"final_response": text, "error": err, "messages": [AIMessage(text)]}
        if err:
            text = partial_response(err, results)
            return {"final_response": text, "messages": [AIMessage(text)]}
        last = state["messages"][-1]
        reply = last.content if isinstance(last, AIMessage) and not last.tool_calls and isinstance(last.content, str) else ""
        report = None
        if reply.strip():
            report = _grounding(state, reply)
            if report.ok or not _output_guard():
                return {"final_response": reply}
            removed["removed_answers"] = 1
            log.warning("reply rejected by grounding guard unsupported=%d promises=%d", len(report.unsupported), len(report.promises))
            telemetry.count("studyqa_guard_rejections", guard="promise" if report.promises else "unsupported_fact")
            telemetry.child("guard.grounding", 0, ok=False, code="reply_rejected", **{
                "guard.unsupported": len(report.unsupported), "guard.promises": len(report.promises)})
        if report is not None and not any(r["ok"] for r in results):
            text = UNGROUNDED_TEXT
            return {"final_response": text, "messages": [AIMessage(content=text, id=last.id)]}
        if report is not None and not any(r["name"] == "program_search" and r["ok"] for r in results):
            text = "\n\n".join([UNGROUNDED_TEXT, *_result_lines(results)])
            return {"final_response": text, "messages": [AIMessage(content=text, id=last.id)]}
        if any(r["name"] == "program_search" and r["ok"] for r in results):
            text = "\n\n".join(_result_lines(results))
            text += "\n\nResults above are from the completed tools. Any additional requested analysis may be incomplete."
            if isinstance(last, AIMessage) and last.tool_calls:
                return {"final_response": text, "error": {"code": "max_rounds"},
                        "messages": [AIMessage(content=text, id=last.id)]}
            return {"final_response": text, "messages": [AIMessage(content=text, id=last.id)]}
        text = last.content if isinstance(last, AIMessage) else ""
        if isinstance(last, AIMessage) and last.tool_calls:  # stopped by the round limit
            error = {"code": "max_rounds"}
            text = (text + "\n\n" if text else "") + partial_response(error, state.get("tool_results") or [])
            return {"final_response": text, "error": error, "messages": [AIMessage(content=text, id=last.id)]}
        if not text.strip():
            error = {"code": "llm_error", "stage": "after_tools" if state.get("tool_results") else "initial"}
            text = partial_response(error, state.get("tool_results") or [])
            return {"final_response": text, "error": error, "messages": [AIMessage(content=text, id=last.id)]}
        return {"final_response": text}

    g = StateGraph(StudentState)
    g.add_node("load_context", telemetry.node("load_context", load_context))
    g.add_node("agent", telemetry.node("agent", agent))
    g.add_node("tools", telemetry.node("tools", run_tools))
    g.add_node("finalize", telemetry.node("finalize", finalize))
    g.add_edge(START, "load_context")
    routes = {"tools": "tools", "finalize": "finalize"}
    if prompts.several_agents():
        g.add_node("coordinator", telemetry.node("coordinator", coordinator))
        g.add_node("handover", telemetry.node("handover", handover))
        g.add_edge("load_context", "coordinator")
        g.add_edge("coordinator", "agent")
        g.add_edge("handover", "agent")
        routes["handover"] = "handover"
    else:
        g.add_edge("load_context", "agent")
    g.add_conditional_edges("agent", route, routes)
    g.add_conditional_edges("tools", after_tools, {"agent": "agent", "finalize": "finalize"})
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)
