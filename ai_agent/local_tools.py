"""Backend-controlled tool offered to the model: save_student_information.

The model only EXTRACTS values from what the student said. This tool runs in the backend with
the authenticated student_id, validates every value with the same rules as the profile form,
and refuses to silently overwrite an existing academic/personal value unless the student
explicitly corrected it (is_correction=true). It is deliberately not an MCP tool: account and
profile CRUD belong to the backend.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any

from langchain_core.tools import StructuredTool

from backend.services import memory_service, student_service
from mcp_server.countries import country_code
from mcp_server.tools.profile_extraction import StudentProfileInput, extract_profile

from .tool_validation import validate_arguments

SAVE_TOOL_NAME = "save_student_information"
RECALL_TOOL_NAME = "recall_memory"

_FIELDS = {
    "bachelor_field": ("string", "Bachelor's major in English, e.g. 'Computer Science'"),
    "bachelor_degree": ("string", "Degree title, e.g. 'BSc Computer Engineering'"),
    "university_name": ("string", "University of the bachelor's degree, in English if known"),
    "gpa": ("number", "GPA exactly as stated"),
    "gpa_scale": ("number", "Maximum of the GPA scale (4, 5, 100 ...). Only if the student said it"),
    "graduation_year": ("integer", "Year of graduation"),
    "ielts_score": ("number", "IELTS overall band 0-9"),
    "toefl_score": ("integer", "TOEFL iBT 0-120"),
    "ielts_lowest": ("number", "Lowest IELTS part score 0-9"),
    "english_level": ("string", "CEFR A1-C2 or Native"),
    "german_level": ("string", "German level, CEFR A1-C2 or Native"),
    "age": ("integer", "Age in years"),
    "nationality": ("string", "Country or nationality, e.g. 'Egypt'"),
    "preferred_countries": ("array", "Countries the student wants, e.g. ['Germany']"),
    "preferred_fields": ("array", "Subjects the student wants to study, in English"),
    "desired_degree": ("string", "e.g. 'Master'"),
    "max_budget": ("number", "Maximum tuition the student can pay"),
    "preferred_currency": ("string", "Currency of max_budget: EUR, USD or GBP"),
    "preferred_language": ("string", "Preferred language of instruction, e.g. English"),
}

# Reversible changes that wait for approval when the student chose "ask me first".
HOLDABLE = {SAVE_TOOL_NAME, "create_application", "manage_application_documents"}


def describe(name: str, args: dict) -> str:
    if name == "create_application":
        return f"Start tracking an application for program {args.get('program_id')}"
    if name == "manage_application_documents":
        return f"{str(args.get('operation', 'change')).replace('_', ' ').capitalize()} a document of application {args.get('application_id')}"
    fields = ", ".join(k.replace("_", " ") for k in args if k != "is_correction")
    return f"Save to your profile: {fields}"


DESCRIPTION = """Save personal/academic facts or preferences explicitly stated by the logged-in student, including within a search. Omit guesses and unknown values. If needs_confirmation is returned, ask the student to confirm before setting is_correction=true. Explain any invalid values."""


def schema() -> dict:
    props: dict[str, Any] = {}
    for name, (t, desc) in _FIELDS.items():
        props[name] = {"type": t, "description": desc}
        if t == "array":
            props[name]["items"] = {"type": "string"}
    props["unrestricted"] = {"type": "array", "items": {"type": "string",
                             "enum": ["country", "budget", "language", "field", "university", "deadline"]},
                             "description": "Preferences the student explicitly left open"}
    props["is_correction"] = {"type": "boolean", "description": "true when the student corrects an earlier value"}
    return {"type": "object", "properties": props, "required": []}


def langchain_tool() -> StructuredTool:
    async def _blocked(**_: Any) -> str:
        raise RuntimeError("executed by the StudyQA tool node")
    return StructuredTool.from_function(coroutine=_blocked, name=SAVE_TOOL_NAME, description=DESCRIPTION, args_schema=schema())


RECALL_DESCRIPTION = """Look up what this student searched for, opened or compared in earlier conversations. Use when they refer to past work ("last time", "the ones I looked at"). Not for profile facts, application status, or finding new programs. Results hold names and filters only: name the date of each record you use, and call the search or details tool again before stating fees, deadlines or requirements."""
RECALL_SCHEMA = {"type": "object", "required": ["query"], "properties": {
    "query": {"type": "string", "minLength": 1, "maxLength": 300, "description": "What to look for, in English, e.g. 'robotics Germany'"}}}


def recall_tool() -> StructuredTool:
    async def _blocked(**_: Any) -> str:
        raise RuntimeError("executed by the StudyQA tool node")
    return StructuredTool.from_function(coroutine=_blocked, name=RECALL_TOOL_NAME, description=RECALL_DESCRIPTION, args_schema=RECALL_SCHEMA)


async def recall_memory(user_id: int, raw_args: Any) -> tuple[bool, dict | None, dict | None, list[str], dict]:
    """Returns (ok, data, error, repairs, clean_args). user_id comes from the session, never from the model."""
    outcome = validate_arguments(raw_args, RECALL_SCHEMA)
    if not outcome.ok:
        return False, None, {"code": "invalid_arguments", "message": "Fix the arguments and call again.", "details": outcome.errors}, outcome.repairs, outcome.arguments
    data = await asyncio.to_thread(memory_service.recall, user_id, outcome.arguments["query"])
    return True, data, None, outcome.repairs, outcome.arguments


_EMPTY_WORDS = {"unknown", "n/a", "na", "none", "null", "not stated", "not specified", "not provided"}


def drop_unstated(args: Any, said: list[str]) -> tuple[Any, list[str]]:
    """Remove placeholders, and a nationality that the student never mentioned (a university in Cairo does not make someone Egyptian).

    Only text in Latin letters can be checked against the country list, so other text keeps the value.
    """
    if not isinstance(args, dict):
        return args, []
    dropped = [k for k, v in args.items() if isinstance(v, str) and v.strip().lower() in _EMPTY_WORDS]
    code = country_code(args["nationality"]) if isinstance(args.get("nationality"), str) and "nationality" not in dropped else None
    text = " ".join(said)
    if code and not re.search(r"[^\W\d_a-zA-Z\u00c0-\u024f]", text):
        words = re.findall(r"[^\W\d_]+", text)
        phrases = {" ".join(words[i:i + n]) for n in range(1, 6) for i in range(len(words)) if len(words[i]) > 2 or words[i].isupper()}
        if not any(country_code(p) == code or country_code(p.removesuffix("s")) == code for p in phrases):
            dropped.append("nationality")
    return {k: v for k, v in args.items() if k not in dropped}, dropped


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) < 1e-9
    if isinstance(a, str) and isinstance(b, str):
        return a.strip().lower() == b.strip().lower()
    return a == b


def _save_sync(student_id: int, args: dict) -> dict:
    unrestricted = args.pop("unrestricted", None) or []
    is_correction = bool(args.pop("is_correction", False))
    current = student_service.get_profile(student_id)
    out: dict[str, Any] = {"saved": {}, "needs_confirmation": [], "invalid": [], "unrestricted": current.get("unrestricted_preferences", [])}
    if args:
        normalized = extract_profile(StudentProfileInput(save=False, **args))
        out["invalid"] = [i.model_dump(mode="json") for i in normalized.invalid_fields]
        to_save = {}
        for k, v in normalized.profile.items():
            old = current.get(k)
            if k in student_service.SENSITIVE_FIELDS and old not in (None, "", []) and not _same(old, v) and not is_correction:
                out["needs_confirmation"].append({"field": k, "current": old, "new": v})
            elif not _same(old, v):
                to_save[k] = args[k]
        if to_save:
            res = student_service.update_profile(student_id, to_save)
            if res["action"] == "updated":
                out["saved"] = {k: res["stored_profile"].get(k) for k in to_save}
            else:
                out["invalid"].extend(res["invalid_fields"])
    if unrestricted:
        out["unrestricted"] = student_service.set_unrestricted(student_id, add=unrestricted)
    return out


async def save_student_information(student_id: int, raw_args: Any) -> tuple[bool, dict | None, dict | None, list[str], dict]:
    """Returns (ok, data, error, repairs, clean_args)."""
    outcome = validate_arguments(raw_args, schema())
    if not outcome.ok:
        return False, None, {"code": "invalid_arguments", "message": "Fix the arguments and call again.",
                             "details": outcome.errors}, outcome.repairs, outcome.arguments
    try:
        data = await asyncio.to_thread(_save_sync, student_id, dict(outcome.arguments))
    except Exception as exc:  # validation / database errors become a tool error the model can explain
        msg = getattr(exc, "message", None) or "Could not save the information."
        return False, None, {"code": getattr(exc, "code", "save_failed"), "message": msg}, outcome.repairs, outcome.arguments
    return True, data, None, outcome.repairs, outcome.arguments
