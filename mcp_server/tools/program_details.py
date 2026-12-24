"""get_program_details: everything stored about one program (or a few), including the full
requirements and description text that program_search does not return."""
from __future__ import annotations

from urllib.parse import urlsplit
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..costs import read_costs, tuition_text
from ..db import get_connection
from ..errors import NotFound
from ..normalization import languages_in
from ..readiness import DOCUMENT_TYPES, GAP_TEXT, PROGRAM_STATUS_TEXT, read_deadlines, read_requirements, read_reviews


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


def _public_source_url(value: object) -> str | None:
    if not isinstance(value, str) or not value or any(c.isspace() or ord(c) < 32 for c in value) or "\\" in value:
        return None
    try:
        url = urlsplit(value)
        if url.scheme.lower() not in {"http", "https"} or not url.hostname or url.username is not None or url.password is not None:
            return None
        _ = url.port
        return value
    except ValueError:
        return None


def _field_source(audit: dict, current_value: str | None) -> dict | None:
    """Return only public provenance for the latest matching promotion."""
    if current_value is None or audit.get("new_value") != current_value:
        return None
    saved = audit.get("evidence_snapshot")
    if not isinstance(saved, dict):
        return None
    choice = saved.get("choice")
    if (not isinstance(choice, dict) or choice.get("proposed_value") != current_value
            or choice.get("status") != "eligible_for_confirmation"):
        return None
    attestation = choice.get("local_attestation")
    if not isinstance(attestation, dict) or attestation.get("decision") != "accepted":
        return None
    checked_at = attestation.get("freshness_checked_at")
    supporting = choice.get("supporting_sources")
    payload = attestation.get("applicability")
    statement = payload.get("attestation") if isinstance(payload, dict) else None
    if (not isinstance(checked_at, str) or not isinstance(supporting, list)
            or not isinstance(statement, dict) or statement.get("official_and_relevant") is not True
            or statement.get("unconditional") is not True):
        return None
    checked_sources = [{"source": item.get("source"), "evidence": item.get("evidence")}
                       for item in supporting if isinstance(item, dict)]
    if len(checked_sources) != len(supporting) or checked_sources != statement.get("checked_sources"):
        return None
    sources = []
    for item in supporting:
        if not isinstance(item, dict) or not isinstance(item.get("source"), dict):
            continue
        source = item["source"]
        url = _public_source_url(source.get("final_url"))
        if url:
            title = source.get("title")
            sources.append({"url": url, "title": title if isinstance(title, str) else None})
    if not sources:
        return None
    return {"sources": sources, "source_checked_at": checked_at,
            "review_type": "local_operator_attestation", "identity_authenticated": False,
            "authority_independently_verified": False}


def get_program_details(p: ProgramDetailsInput) -> dict:
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT p.*, u.name AS university_name, u.country, u.city, u.website, u.description AS university_description
               FROM programs p JOIN universities u USING (university_id) WHERE p.program_id = ANY(%s)""",
            (p.program_ids,)).fetchall()
        # Migration 005 is optional for legacy catalogues. Only the newest audit
        # can describe the current value; never fall back to an older matching row.
        costs = read_costs(conn, p.program_ids)
        reviews, rules, deadlines = (read(conn, p.program_ids) for read in (read_reviews, read_requirements, read_deadlines))
        from .scholarships import for_program
        funding = {r["program_id"]: for_program(conn, r["program_id"]) for r in rows}
        exists = conn.execute("SELECT to_regclass('public.research_promotion_audit') IS NOT NULL AS present").fetchone()["present"]
        audits = (conn.execute(
            """SELECT DISTINCT ON (program_id) program_id, new_value, evidence_snapshot
               FROM public.research_promotion_audit WHERE field_name = 'field' AND program_id = ANY(%s)
               ORDER BY program_id, promoted_at DESC, audit_id DESC""", (p.program_ids,)).fetchall()
                  if exists else [])
        from ..research_observations import read_observations
        observations = read_observations(conn, p.program_ids)
        from research_engine.program_availability import read_availability
        availability = read_availability(conn,p.program_ids)
        scholarship_exists = conn.execute("SELECT to_regclass('public.research_scholarship_evidence') IS NOT NULL AS present").fetchone()['present']
        scholarships = conn.execute('''SELECT s.scholarship_id,s.university_id,s.program_id,s.name,s.provider,s.coverage,
            s.eligibility,s.source_url,e.retrieved_at,e.verification_status FROM scholarships s
            JOIN research_scholarship_evidence e USING(scholarship_id)
            WHERE s.university_id=ANY(%s) OR s.program_id=ANY(%s) ORDER BY s.name''',
            (list({r['university_id'] for r in rows}),p.program_ids)).fetchall() if scholarship_exists else []
        regulations = {}
        if scholarships and conn.execute("SELECT to_regclass('public.research_scholarship_regulation_audit') IS NOT NULL AS present").fetchone()['present']:
            for item in conn.execute('''SELECT DISTINCT ON (scholarship_id) scholarship_id,source_url,retrieved_at,verification_status
                FROM research_scholarship_regulation_audit WHERE scholarship_id=ANY(%s) ORDER BY scholarship_id,regulation_id DESC''',
                ([s['scholarship_id'] for s in scholarships],)):
                regulations[item['scholarship_id']] = {**item,'retrieved_at':item['retrieved_at'].isoformat()}
        enrichment_exists = conn.execute("SELECT to_regclass('public.research_enrichment_audit') IS NOT NULL AS present").fetchone()['present']
        enrichment = conn.execute("""SELECT DISTINCT ON (program_id, field_name) program_id,
            field_name, new_value, evidence, verification_status, changed_at
            FROM research_enrichment_audit WHERE program_id = ANY(%s)
            ORDER BY program_id, field_name, audit_id DESC""", (p.program_ids,)).fetchall() if enrichment_exists else []
    audit_by_program = {r["program_id"]: r for r in audits}
    found = {r["program_id"]: r for r in rows}
    missing = [i for i in p.program_ids if i not in found]
    if missing and not rows:
        raise NotFound(f"Programs not found: {missing}", program_ids=missing)
    programs = []
    for pid in p.program_ids:
        r = found.get(pid)
        if r is None:
            continue
        review = reviews.get(pid)
        r["review_status"] = review and review["status"]
        due = next((d for d in deadlines.get(pid, []) if d["open"]), None)
        if review:   # the older catalogue values stay in the database, but an official record replaces them here
            r |= {"tuition_amount": None, "tuition_currency": None, "requirements": None, "application_deadline": None,
                  "program_url": review["official_url"] or r["program_url"]}
        req, req_cut = _cut(r["requirements"], p.max_text_chars)
        desc, desc_cut = _cut(r["description"], p.max_text_chars)
        provenance = []
        for entry in enrichment:
            name = entry['field_name']
            if entry['program_id'] != pid:
                continue
            current = r.get(name)
            if current is None or (Decimal(entry['new_value']) != Decimal(current) if name == 'duration_months'
                                   else entry['new_value'] != current):
                continue
            sources = [{"url": _public_source_url(item['source']['final_url']),
                        "title": item['source']['title'], "retrieved_at": item['source']['retrieved_at'],
                        "excerpt": item['reference']['excerpt']} for item in entry['evidence']]
            provenance.append({'field': name, 'verification_status': entry['verification_status'],
                               'sources': sources, 'changed_at': entry['changed_at'].isoformat()})
        programs.append({
            "program_id": r["program_id"], "name": r["name"], "field": r["field"], "degree_level": r["degree_level"],
            "field_source": _field_source(audit_by_program[pid], r["field"]) if pid in audit_by_program else None,
            "research_observations": observations.get(pid, []),
            "availability_evidence": availability.get(pid),
            "scholarship_opportunities": [{**item,'retrieved_at':item['retrieved_at'].isoformat(),
                'regulation':regulations.get(item['scholarship_id']),
                'applicability':'program_linked' if item['program_id']==pid else 'university_opportunity_check_eligibility'}
                for item in scholarships if item['program_id']==pid or (item['program_id'] is None and item['university_id']==r['university_id'])],
            "enrichment_provenance": provenance,
            "languages": languages_in(r["language"]), "language_raw": r["language"],
            "duration_months": float(r["duration_months"]) if r["duration_months"] is not None else None,
            "tuition_text": tuition_text(r, costs.get(pid)), "costs": costs.get(pid, []),
            "tuition_amount": float(r["tuition_amount"]) if r["tuition_amount"] is not None and pid not in costs else None,
            "tuition_currency": None if pid in costs else r["tuition_currency"], "tuition_period": "not_recorded",
            "scholarships_to_check": [{"scholarship_id": s["scholarship_id"], "name": s["name"]} for s in funding[pid]],
            "application_deadline": due["closes_on"] if due else r["application_deadline"].isoformat() if r["application_deadline"] else None,
            "deadline_status": "official" if due else "estimated" if r["application_deadline"] else "missing",
            "review": review and review | {"status_text": PROGRAM_STATUS_TEXT.get(review["status"]), "requirements_text": GAP_TEXT.get(review["requirements_status"])},
            "official_deadlines": [{k: d[k] for k in ("intake", "applicant_group", "closes_on", "year_stated", "open", "note", "source_url")} for d in deadlines.get(pid, [])],
            "admission_requirements": [{"requirement": x["summary"], "category": x["category"], "applies": x["applies"], "condition": x["condition"],
                                        "applicant_group": x["applicant_group"], "one_of": x["any_of"], "document": DOCUMENT_TYPES.get(x["document_type"]),
                                        "source_url": x["source_url"], "checked_on": x["checked_on"].isoformat()} for x in rules.get(pid, [])],
            "requirements_text": req, "requirements_truncated": req_cut,
            "description": desc, "description_truncated": desc_cut,
            "program_url": r["program_url"], "source_url": r["source_url"],
            "last_verified_at": r["last_verified_at"].isoformat() if r["last_verified_at"] else None,
            "university": {"university_id": r["university_id"], "name": r["university_name"], "country": r["country"],
                           "city": r["city"], "website": r["website"]},
            "unavailable_data": [k for k, v in {"field": r["field"], "tuition": r["tuition_amount"] if pid not in costs else next((c["status"] for c in costs[pid] if c["status"] in ("fee", "no_tuition")), None),
                                                "application_deadline": due or r["application_deadline"],
                                                "duration": r["duration_months"], "requirements": rules.get(pid) or r["requirements"],
                                                "language": r["language"]}.items() if v is None],
        })
    notes = ["Requirements, fees and deadlines come from official pages where a source is shown. Other values come from an older catalogue. Confirm everything on the official page before you apply."]
    if missing:
        notes.append(f"Programs not found: {missing}")
    return {"programs": programs, "not_found": missing, "notes": notes}
