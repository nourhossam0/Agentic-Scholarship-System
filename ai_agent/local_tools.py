"""Backend-controlled tool offered to the model: save_student_information.

The model only EXTRACTS values from what the student said. This tool runs in the backend with
the authenticated student_id, validates every value with the same rules as the profile form,
and refuses to silently overwrite an existing academic/personal value unless the student
explicitly corrected it (is_correction=true). It is deliberately not an MCP tool: account and
profile CRUD belong to the backend.
"""
from __future__ import annotations

import asyncio
from typing import Any

from langchain_core.tools import StructuredTool

from backend.services import student_service
from mcp_server.tools.profile_extraction import StudentProfileInput, extract_profile

from .tool_validation import validate_arguments

SAVE_TOOL_NAME = "save_student_information"

_FIELDS = {
    "bachelor_field": ("string", "Bachelor's major in English, e.g. 'Computer Science'"),
    "bachelor_degree": ("string", "Degree title, e.g. 'BSc Computer Engineering'"),
    "university_name": ("string", "University of the bachelor's degree, in English if known"),
    "gpa": ("number", "GPA exactly as stated"),
    "gpa_scale": ("number", "Maximum of the GPA scale (4, 5, 100 ...). Only if the student said it"),
    "graduation_year": ("integer", "Year of graduation"),
    "ielts_score": ("number", "IELTS overall band 0-9"),
    "toefl_score": ("integer", "TOEFL iBT 0-120"),
    "english_level": ("string", "CEFR A1-C2 or Native"),
    "age": ("integer", "Age in years"),
    "nationality": ("string", "Country or nationality, e.g. 'Egypt'"),
    "preferred_countries": ("array", "Countries the student wants, e.g. ['Germany']"),
    "preferred_fields": ("array", "Subjects the student wants to study, in English"),
    "desired_degree": ("string", "e.g. 'Master'"),
    "max_budget": ("number", "Maximum tuition the student can pay"),
    "preferred_currency": ("string", "Currency of max_budget: EUR, USD or GBP"),
    "preferred_language": ("string", "Preferred language of instruction, e.g. English"),
}

DESCRIPTION = """Save information the logged-in student just told you about themselves or their preferences (GPA, GPA scale, major, university, degree, graduation year, test scores, age, nationality, preferred countries/fields/language, budget).
USE whenever the student states new personal/academic facts or preferences, even inside a search request.
DO NOT use for guesses: send only values the student actually said. If they don't know a value (e.g. GPA scale), leave it out.
ARGUMENTS: any subset of the fields. unrestricted: list of preferences the student explicitly left open, from: country, budget, language, field, university, deadline. is_correction: true only when the student corrects a value they gave before.
RETURNS: saved (stored values), needs_confirmation (existing values that would change: ask the student to confirm, then call again with is_correction=true), invalid (value + reason: tell the student), unrestricted."""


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
