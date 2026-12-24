"""Student profile and preferences (the existing `students` table is the source of truth).

Validation reuses the MCP server's profile_extraction rules, so the form, the chat and the MCP
tool accept exactly the same values. Every function takes the authenticated student_id.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from mcp_server.db import get_connection
from mcp_server.errors import InvalidInput, NotFound
from mcp_server.tools.profile_extraction import PROFILE_FIELDS, StudentProfileInput, extract_profile

ACADEMIC_FIELDS = ["bachelor_degree", "bachelor_field", "university_name", "gpa", "gpa_scale", "graduation_year",
                   "english_level", "ielts_score", "toefl_score"]
LANGUAGE_DETAILS = ["ielts_lowest", "german_level"]   # useful for some programs only, so not part of the completeness count
PERSONAL_FIELDS = ["name", "email", "age", "nationality"]
PREFERENCE_FIELDS = ["preferred_countries", "preferred_fields", "desired_degree", "max_budget", "preferred_currency",
                     "preferred_language"]
# Changing an existing value of these needs an explicit correction / confirmation from the student.
SENSITIVE_FIELDS = set(ACADEMIC_FIELDS + LANGUAGE_DETAILS) | {"name", "email", "age", "nationality"}
UNRESTRICTED_KEYS = {"country": ["preferred_countries"], "budget": ["max_budget"], "language": ["preferred_language"],
                     "field": ["preferred_fields"], "university": [], "deadline": []}


def _plain(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    return v.isoformat() if hasattr(v, "isoformat") else v


def get_profile(student_id: int) -> dict:
    with get_connection() as conn:
        row = conn.execute(f"SELECT student_id, {', '.join(PROFILE_FIELDS)}, unrestricted_preferences, updated_at "
                           "FROM students WHERE student_id = %s", (student_id,)).fetchone()
    if row is None:
        raise NotFound("Student profile not found.")
    return {k: _plain(v) for k, v in row.items()}


def profile_summary(profile: dict) -> dict:
    """Known / unknown / unrestricted split used by the UI and the agent context."""
    unrestricted = set(profile.get("unrestricted_preferences") or [])
    known = {k: profile[k] for k in PROFILE_FIELDS if profile.get(k) not in (None, [], "")}
    unknown = [k for k in ACADEMIC_FIELDS + PREFERENCE_FIELDS + ["age"] if k not in known
               and not any(k in UNRESTRICTED_KEYS[u] for u in unrestricted)]
    total = len(ACADEMIC_FIELDS) + 1
    done = sum(1 for k in ACADEMIC_FIELDS + ["age"] if k in known)
    return {"known": known, "unknown": unknown, "unrestricted": sorted(unrestricted),
            "academic_completeness": round(100 * done / total)}


def update_profile(student_id: int, values: dict, *, clear: list[str] | None = None) -> dict:
    """Validate and save supplied fields; omitted fields keep their values. All-or-nothing:
    if any supplied value is invalid nothing is saved and the per-field errors are returned."""
    values = {k: v for k, v in values.items() if v is not None and v != "" and v != []}
    unknown = set(values) - set(PROFILE_FIELDS)
    if unknown:
        raise InvalidInput(f"Unknown profile fields: {sorted(unknown)}")
    res = extract_profile(StudentProfileInput(student_id=student_id, save=True, clear_fields=clear or [], **values))
    out = res.model_dump(mode="json")
    # Giving a concrete preference removes the matching "unrestricted" marker.
    lifted = [u for u, cols in UNRESTRICTED_KEYS.items() if any(c in values for c in cols)]
    if lifted and res.action == "updated":
        set_unrestricted(student_id, remove=lifted)
    return out


def set_unrestricted(student_id: int, add: list[str] | None = None, remove: list[str] | None = None) -> list[str]:
    add, remove = set(add or []), set(remove or [])
    bad = (add | remove) - set(UNRESTRICTED_KEYS)
    if bad:
        raise InvalidInput(f"Unknown preference keys {sorted(bad)}; allowed {sorted(UNRESTRICTED_KEYS)}")
    with get_connection() as conn:
        row = conn.execute("SELECT unrestricted_preferences FROM students WHERE student_id = %s FOR UPDATE", (student_id,)).fetchone()
        if row is None:
            raise NotFound("Student profile not found.")
        current = (set(row["unrestricted_preferences"] or []) | add) - remove
        # "any country" replaces a stored country list, etc. (explicit preference change by the student)
        cleared = [c for u in add for c in UNRESTRICTED_KEYS[u]]
        sets = ", ".join(f"{c} = NULL" for c in cleared)
        conn.execute(f"UPDATE students SET unrestricted_preferences = %s{', ' + sets if sets else ''}, updated_at = now() "
                     "WHERE student_id = %s", (sorted(current), student_id))
    return sorted(current)
