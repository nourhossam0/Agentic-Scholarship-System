"""Local candidate inspection and snapshot-bound review decisions.

This module deliberately provides no catalogue mutation or agent/API endpoint.
Connections must use psycopg's dict_row factory. The caller owns transactions.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone

from psycopg.types.json import Jsonb

from .candidate_store import _snapshot, get_candidate, preview_program


REVIEW_SECTIONS = frozenset({"university", "program", "study_options", "financial",
                             "academic", "language", "professional", "documents",
                             "deadlines", "application"})


def reviewed_record(snapshot: dict, section: str, index: int | None = None) -> dict:
    """Select an entire immutable record, including its scope and provenance."""
    if section not in REVIEW_SECTIONS:
        raise ValueError("Unknown review section")
    record = snapshot[section]
    if isinstance(record, list):
        if type(index) is not int or index < 0 or index >= len(record):
            raise ValueError("A valid record index is required")
        record = record[index]
    elif index is not None:
        raise ValueError("This section does not take an index")
    return record


def inspect_candidate(conn, candidate_id: str) -> dict:
    found = get_candidate(conn, candidate_id)
    if found is None:
        raise ValueError("Candidate not found")
    result, linkage = found
    current = preview_program(conn, result)
    reviews = conn.execute(
        "SELECT * FROM research_candidate_reviews WHERE candidate_id = %s ORDER BY review_id",
        (candidate_id,),
    ).fetchall()
    return {"candidate_id": candidate_id, "linkage": linkage,
            "current_match": current.__dict__, "snapshot": result.model_dump(mode="json"),
            "reviews": reviews,
            "limitations": ["Evidence references do not establish semantic correctness, applicability, currency or source authority.",
                            "Catalogue promotion and creation are not implemented; all fields remain in candidate storage."]}


def review_selection(snapshot: dict, section: str, index: int | None, field: str,
                     candidate_index: int | None = None) -> dict:
    """Describe one field and optionally one value, with its unapproved context.

    Indexes refer to this exact snapshot; other values and context are not approved.
    """
    record = reviewed_record(snapshot, section, index)
    if not isinstance(field, str) or field == "provenance" or field not in record:
        raise ValueError("Unknown review field")
    state = record.get("provenance", {}).get(field)
    if not isinstance(state, dict) or not isinstance(state.get("candidates"), list):
        raise ValueError("Field has no provenance")
    candidates = state["candidates"]
    if candidate_index is not None and (type(candidate_index) is not int
                                         or not 0 <= candidate_index < len(candidates)):
        raise ValueError("Invalid candidate index")
    selected = candidates[candidate_index] if candidate_index is not None else None
    path = f"{section}[{index}].{field}" if index is not None else f"{section}.{field}"
    return deepcopy({"field_path": path, "section": section, "record_index": index,
                     "field": field, "field_value": record[field], "field_state": state,
                     "candidate_index": candidate_index, "selected_candidate": selected,
                     "record_context": record})


def record_review(conn, candidate_id: str, section: str, index: int | None,
                  field: str, candidate_index: int | None, decision: str,
                  reviewer: str, notes: str) -> None:
    """Insert one decision. Caller must use a non-autocommit transaction.

    The decision covers only the selected field candidate, not its context or
    other values. An unselected field can only be marked needs_review.
    """
    if conn.autocommit:
        raise ValueError("Review requires a non-autocommit connection")
    if decision not in {"accepted", "rejected", "needs_review"}:
        raise ValueError("Invalid decision")
    if not isinstance(reviewer, str) or not isinstance(notes, str) or not reviewer.strip() or not notes.strip():
        raise ValueError("Reviewer and notes are required")
    # Keep the snapshot stable until the caller commits or rolls back. This is
    # not a substitute for database permissions preventing later modification.
    locked = conn.execute(
        "SELECT candidate_id FROM research_program_candidates WHERE candidate_id = %s FOR SHARE",
        (candidate_id,),
    ).fetchone()
    if locked is None:
        raise ValueError("Candidate not found")
    found = get_candidate(conn, candidate_id)
    if found is None:
        raise ValueError("Candidate not found")
    result, _ = found
    actual_id, snapshot = _snapshot(result)
    if actual_id != candidate_id:
        raise ValueError("Candidate snapshot does not match its identifier")
    selection = review_selection(snapshot, section, index, field, candidate_index)
    selected = selection["selected_candidate"]
    if decision in {"accepted", "rejected"} and selected is None:
        raise ValueError("Select a candidate value for this decision")
    if decision == "accepted" and selected.get("rejected_reason"):
        raise ValueError("Cannot accept a candidate rejected during extraction")
    conn.execute(
        """INSERT INTO research_candidate_reviews
           (candidate_id, field_path, decision, reviewer, notes, applicability, evidence)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (candidate_id, selection["field_path"], decision, reviewer, notes,
         Jsonb({"review_contract": "field_value_v1", **selection}),
         Jsonb(selected["evidence"] if selected else [])),
    )


def record_local_attestation(conn, candidate_id: str, section: str, index: int | None,
                             field: str, candidate_index: int, *, operator: str,
                             source_checked_at: datetime, official_and_relevant: bool,
                             unconditional: bool, scope_notes: str, notes: str) -> None:
    """Record an operator's explicit assertions, not independently verified facts.

    The operator asserts that every cited source and excerpt for the selected
    value was checked at the supplied time. Caller owns commit or rollback.
    """
    if conn.autocommit:
        raise ValueError("Attestation requires a non-autocommit connection")
    if any(not isinstance(v, str) or not v.strip() for v in (operator, scope_notes, notes)):
        raise ValueError("Operator, scope notes and notes are required")
    if type(official_and_relevant) is not bool or type(unconditional) is not bool:
        raise ValueError("Explicit boolean assertions are required")
    if (not isinstance(source_checked_at, datetime) or source_checked_at.tzinfo is None
            or source_checked_at.utcoffset() is None or source_checked_at > datetime.now(timezone.utc)):
        raise ValueError("Source check time must be timezone-aware and not in the future")
    row = conn.execute("SELECT candidate_id FROM research_program_candidates WHERE candidate_id = %s FOR SHARE",
                       (candidate_id,)).fetchone()
    if row is None:
        raise ValueError("Candidate not found")
    result, _ = get_candidate(conn, candidate_id)
    actual_id, snapshot = _snapshot(result)
    if actual_id != candidate_id:
        raise ValueError("Candidate snapshot does not match its identifier")
    selection = review_selection(snapshot, section, index, field, candidate_index)
    candidate = selection["selected_candidate"]
    if candidate is None or candidate["rejected_reason"] or not candidate["evidence"]:
        raise ValueError("An extracted candidate with evidence is required")
    sources = {s["source_id"]: s for s in snapshot["sources"]}
    checked_sources = []
    for ref in candidate["evidence"]:
        source = sources.get(ref["source_id"])
        if source is None:
            raise ValueError("Evidence source is missing")
        retrieved = datetime.fromisoformat(source["retrieved_at"].replace("Z", "+00:00"))
        if retrieved.tzinfo is None or source_checked_at < retrieved:
            raise ValueError("Source check must not precede evidence retrieval")
        checked_sources.append({"source": source, "evidence": ref})
    attestation = {"official_and_relevant": official_and_relevant, "unconditional": unconditional,
                   "source_checked_at": source_checked_at.isoformat(), "scope_notes": scope_notes,
                   "checked_sources": checked_sources}
    conn.execute(
        """INSERT INTO research_candidate_reviews
           (candidate_id, field_path, decision, reviewer, notes, applicability, evidence, freshness_checked_at)
           VALUES (%s, %s, 'accepted', %s, %s, %s, %s, %s)""",
        (candidate_id, selection["field_path"], operator, notes,
         Jsonb({"review_contract": "local_attestation_v1", **selection, "attestation": attestation}),
         Jsonb(candidate["evidence"]), source_checked_at),
    )
