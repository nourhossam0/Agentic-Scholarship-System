"""get_program_details: everything stored about one program (or a few), including the full
requirements and description text that program_search does not return."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..db import get_connection
from ..errors import NotFound
from ..normalization import languages_in


class ProgramDetailsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    program_ids: list[int] = Field(..., min_length=1, max_length=5, description="1-5 program ids (from program_search results)")
    max_text_chars: int = Field(2500, ge=200, le=20000, description="Truncate requirements/description to this many characters")

    @field_validator("program_ids")
    @classmethod
    def _ids(cls, v):
        if any(i <= 0 for i in v):
            raise ValueError("program_ids must be positive")
        return list(dict.fromkeys(v))


def _cut(text: str | None, n: int) -> tuple[str | None, bool]:
    if text is None:
        return None, False
    return (text, False) if len(text) <= n else (text[:n].rstrip() + " ...", True)


def get_program_details(p: ProgramDetailsInput) -> dict:
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT p.*, u.name AS university_name, u.country, u.city, u.website, u.description AS university_description
               FROM programs p JOIN universities u USING (university_id) WHERE p.program_id = ANY(%s)""",
            (p.program_ids,)).fetchall()
    found = {r["program_id"]: r for r in rows}
    missing = [i for i in p.program_ids if i not in found]
    if missing and not rows:
        raise NotFound(f"Programs not found: {missing}", program_ids=missing)
    programs = []
    for pid in p.program_ids:
        r = found.get(pid)
        if r is None:
            continue
        req, req_cut = _cut(r["requirements"], p.max_text_chars)
        desc, desc_cut = _cut(r["description"], p.max_text_chars)
        programs.append({
            "program_id": r["program_id"], "name": r["name"], "field": r["field"], "degree_level": r["degree_level"],
            "languages": languages_in(r["language"]), "language_raw": r["language"],
            "duration_months": float(r["duration_months"]) if r["duration_months"] is not None else None,
            "tuition_amount": float(r["tuition_amount"]) if r["tuition_amount"] is not None else None,
            "tuition_currency": r["tuition_currency"], "tuition_period": "not_recorded",
            "application_deadline": r["application_deadline"].isoformat() if r["application_deadline"] else None,
            "deadline_status": "estimated" if r["application_deadline"] else "missing",
            "requirements_text": req, "requirements_truncated": req_cut,
            "description": desc, "description_truncated": desc_cut,
            "program_url": r["program_url"], "source_url": r["source_url"],
            "last_verified_at": r["last_verified_at"].isoformat() if r["last_verified_at"] else None,
            "university": {"university_id": r["university_id"], "name": r["university_name"], "country": r["country"],
                           "city": r["city"], "website": r["website"]},
            "unavailable_data": [k for k, v in {"field": r["field"], "tuition": r["tuition_amount"],
                                                "application_deadline": r["application_deadline"],
                                                "duration": r["duration_months"], "requirements": r["requirements"],
                                                "language": r["language"]}.items() if v is None],
        })
    notes = ["Data comes from StudyQA (an aggregator); requirements, tuition and deadlines must be confirmed on the official program page."]
    if missing:
        notes.append(f"Programs not found: {missing}")
    return {"programs": programs, "not_found": missing, "notes": notes}
