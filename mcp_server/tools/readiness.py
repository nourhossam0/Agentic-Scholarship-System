"""application_readiness: what a student still needs for a program, or which programs need the least.

The judgement itself is in mcp_server/readiness.py, which the eligibility tool uses too, so both always agree.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .. import readiness
from ..countries import country_by_name
from ..db import get_connection
from ..errors import InvalidInput, NotFound
from ..normalization import normalize_country

DocumentType = Literal[tuple(readiness.DOCUMENT_TYPES)]


class ReadinessInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    student_id: int = Field(..., gt=0)
    program_ids: list[int] | None = Field(None, min_length=1, max_length=5, description="Programs to check. Leave empty to rank all programs.")
    document_type: DocumentType | None = Field(None, description="Only programs that ask for this document, e.g. 'motivation_letter'")
    country: str | None = Field(None, description="Only programs in this country")
    limit: int = Field(10, ge=1, le=50)


_PROGRAMS = """SELECT p.program_id, p.name, u.name AS university, u.country FROM programs p JOIN universities u USING (university_id)
               LEFT JOIN program_reviews review ON review.program_id = p.program_id"""


def check_readiness(p: ReadinessInput) -> dict:
    with get_connection() as conn:
        student = readiness.student_row(conn, p.student_id)
        if p.program_ids:
            rows = {r["program_id"]: r for r in conn.execute(f"{_PROGRAMS} WHERE p.program_id = ANY(%s)", (p.program_ids,))}
            if absent := [i for i in p.program_ids if i not in rows]:
                raise NotFound(f"Programs not found: {absent}", program_ids=absent)
            found = readiness.evaluate_many(conn, list(rows), student, p.student_id)
            return {"student_id": p.student_id, "mode": "programs", "programs": [
                dict(rows[i]) | (found.get(i) or {"items": [], "summary": None, "notes": ["We have not reviewed the requirements of this program yet."]})
                for i in dict.fromkeys(p.program_ids)]}
        where, args = "WHERE review.status = 'active' AND review.requirements_status IN ('verified', 'partial')", {}
        if p.country:
            args["country"] = normalize_country(p.country) or country_by_name(p.country)
            if not args["country"]:
                raise InvalidInput(f"Unknown country '{p.country}'.", field="country")
            where += " AND u.country = %(country)s"
        if p.document_type:
            where += " AND EXISTS (SELECT 1 FROM program_requirements r WHERE r.program_id = p.program_id AND r.document_type = %(document)s AND r.applies <> 'optional')"
            args["document"] = p.document_type
        rows = {r["program_id"]: r for r in conn.execute(f"{_PROGRAMS} {where}", args)}
        found = readiness.evaluate_many(conn, list(rows), student, p.student_id)
    # A short list on the official page would look like an easy program, so only complete lists are ranked.
    listed = [i for i in rows if found[i]["items"] and (p.document_type or found[i]["complete"])]
    ranked = sorted(listed, key=lambda i: (found[i]["summary"]["overall"] == "not_eligible", found[i]["summary"]["outstanding"], len(found[i]["summary"]["to_verify"]), rows[i]["name"]))
    programs = []
    for i in ranked[:p.limit]:
        s = found[i]["summary"]
        row = dict(rows[i]) | {k: s[k] for k in ("overall", "outstanding", "missing_documents", "missing_information", "not_satisfied")}
        if p.document_type:
            mine = next(x for x in found[i]["items"] if x["document_type"] == p.document_type)
            row["document"] = {k: mine[k] for k in ("status", "status_text", "explanation", "source_url")}
        programs.append(row)
    notes = ["Programs with the fewest missing documents and data come first. Programs with a rule that you do not meet come last. It is not a chance of admission."]
    if skipped := len(rows) - len(listed):
        notes.append(f"{skipped} more program(s) are left out, because their official page lists only some of the requirements.")
    return {"student_id": p.student_id, "mode": "document" if p.document_type else "ranking", "document_type": p.document_type,
            "total_matches": len(ranked), "programs": programs, "notes": notes}
