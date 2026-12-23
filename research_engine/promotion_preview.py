"""Read-only, conservative preview; this module does not authorize promotion."""
from __future__ import annotations

from dataclasses import asdict
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json

from psycopg.pq import TransactionStatus

from .candidate_review import review_selection
from .candidate_store import _snapshot, get_candidate, preview_program

MAX_AGE_DAYS = 90


def _json(value):
    return json.loads(json.dumps(value, default=lambda v: v.isoformat(), ensure_ascii=False))


def _age(value, now, max_age_days=MAX_AGE_DAYS):
    if value is None:
        return "unknown"
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return "unknown"
    if not isinstance(value, datetime) or value.tzinfo is None:
        return "unknown"
    if value > now:
        return "future"
    return "stale" if now - value > timedelta(days=max_age_days) else "recent"


def preview_promotion(conn, candidate_id: str, *, now: datetime | None = None,
                      max_age_days: int = MAX_AGE_DAYS, _inside_locked_transaction: bool = False) -> dict:
    """Read one consistent snapshot. Requires an idle, non-autocommit dict-row connection.

    The caller must discard this result and re-run all checks before any future
    write; the fingerprint is a comparison aid, not an authorization token.
    """
    expected = TransactionStatus.INTRANS if _inside_locked_transaction else TransactionStatus.IDLE
    if conn.autocommit or conn.info.transaction_status != expected:
        raise ValueError("Preview requires an idle non-autocommit connection")
    if type(max_age_days) is not int or not 1 <= max_age_days <= 3650:
        raise ValueError("max_age_days must be an integer between 1 and 3650")
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Preview time must include a timezone")
    with (nullcontext() if _inside_locked_transaction else conn.transaction()):
        if not _inside_locked_transaction:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        found = get_candidate(conn, candidate_id)
        if found is None:
            raise ValueError("Candidate not found")
        result, linkage = found
        actual_id, snapshot = _snapshot(result)
        if actual_id != candidate_id:
            raise ValueError("Candidate snapshot does not match its identifier")
        match = asdict(preview_program(conn, result))
        identity_ok = (linkage["match_status"] == "matched" and match["status"] == "matched"
                       and linkage["program_id"] == match["program_id"])
        catalogue = None
        if linkage["program_id"] is not None:
            catalogue = conn.execute(
                """SELECT p.program_id, p.university_id, p.name, p.program_url,
                          p.degree_level, p.field, u.name AS university_name
                   FROM programs p JOIN universities u USING (university_id)
                   WHERE p.program_id = %s""", (linkage["program_id"],)).fetchone()
        identity_ok = identity_ok and catalogue is not None
        reviews = conn.execute(
            "SELECT * FROM research_candidate_reviews WHERE candidate_id = %s ORDER BY review_id",
            (candidate_id,),
        ).fetchall()

    # Only program.field is mapped. Fee, deadline and requirement records are
    # retained below but are never flattened into the legacy catalogue.
    state = snapshot["program"]["provenance"]["field"]
    candidates = state["candidates"]
    relevant = [r for r in reviews if r["field_path"] == "program.field"]
    sources = {s["source_id"]: s for s in snapshot["sources"]}
    choices = []
    for idx, candidate in enumerate(candidates):
        selection = review_selection(snapshot, "program", None, "field", idx)
        exact_reviews = []
        attestations = []
        for r in relevant:
            payload = r["applicability"]
            if not isinstance(payload, dict) or r["evidence"] != candidate["evidence"]:
                continue
            if payload == {"review_contract": "field_value_v1", **selection}:
                exact_reviews.append(r)
            elif {k: v for k, v in payload.items() if k != "attestation"} == {
                    "review_contract": "local_attestation_v1", **selection}:
                exact_reviews.append(r)
                attestations.append(r)
        reasons = []
        if not identity_ok:
            reasons.append("identity_unresolved_or_changed")
        if state["status"] != "supported" or len(candidates) != 1:
            reasons.append("field_uncertain_or_competing")
        if candidate["rejected_reason"] or snapshot["program"]["field"] != candidate["value"]:
            reasons.append("candidate_not_selected_by_extraction")
        if not isinstance(candidate["value"], str) or not candidate["value"].strip():
            reasons.append("value_not_representable")
        if not exact_reviews:
            reasons.append("exact_review_missing_or_evidence_mismatch")
        if any(r["decision"] != "accepted" for r in relevant) or any(r not in exact_reviews for r in relevant):
            reasons.append("review_disagreement_or_unrecognized_review")
        refs = candidate["evidence"]
        supporting = []
        for ref in refs:
            source = sources.get(ref["source_id"])
            if not source:
                reasons.append("source_missing")
                continue
            supporting.append({"source": source, "evidence": ref,
                               "retrieval_age": _age(source["retrieved_at"], now, max_age_days)})
            if (_age(source["retrieved_at"], now, max_age_days) != "recent" or source["processing"] != "researched"
                    or source["completeness"] != "complete"):
                reasons.append("source_freshness_or_completeness_uncertain")
            if (source["applicability"] != "program_specific" or ref["applicant_category"]
                    or ref["validity_period"]):
                reasons.append("scope_not_representable")
        if not refs:
            reasons.append("evidence_missing")
        # Latest attestation is explicit local human testimony, not proof of
        # identity or authority. Earlier contradictory decisions still block.
        attested = attestations[-1] if attestations else None
        if not attested:
            reasons.append("local_attestation_missing")
        else:
            att = attested["applicability"].get("attestation")
            expected_sources = [{"source": sources.get(ref["source_id"]), "evidence": ref} for ref in refs]
            if (not isinstance(att, dict) or set(att) != {"official_and_relevant", "unconditional",
                    "source_checked_at", "scope_notes", "checked_sources"}
                    or att.get("official_and_relevant") is not True or att.get("unconditional") is not True
                    or not isinstance(att.get("scope_notes"), str) or not att["scope_notes"].strip()
                    or not attested["reviewer"].strip() or not attested["notes"] or not attested["notes"].strip()
                    or att.get("checked_sources") != expected_sources):
                reasons.append("local_attestation_incomplete_or_inapplicable")
            checked = attested["freshness_checked_at"]
            try:
                declared = datetime.fromisoformat(att.get("source_checked_at", "").replace("Z", "+00:00")) if isinstance(att, dict) else None
            except (ValueError, AttributeError, TypeError):
                declared = None
            if (checked is None or declared is None or declared.tzinfo is None or declared != checked
                    or _age(checked, now, max_age_days) != "recent"
                    or _age(attested["reviewed_at"], now, max_age_days) != "recent"):
                reasons.append("attestation_freshness_unknown_or_stale")
            if checked is not None:
                for item in supporting:
                    try:
                        retrieved = datetime.fromisoformat(item["source"]["retrieved_at"].replace("Z", "+00:00"))
                        if retrieved.tzinfo is None or checked < retrieved:
                            reasons.append("check_precedes_retrieval")
                    except (ValueError, TypeError):
                        reasons.append("check_precedes_retrieval")
        choices.append({"candidate_index": idx, "proposed_value": candidate["value"],
                        "current_value": catalogue["field"] if catalogue else None,
                        "field_status": state["status"], "supporting_sources": supporting,
                        "reviews": exact_reviews, "local_attestation": attested,
                        "mapping_representable": isinstance(candidate["value"], str) and state["status"] == "supported"
                                                 and len(candidates) == 1 and not any(
                                                     x in reasons for x in ("scope_not_representable", "value_not_representable")),
                        "status": "blocked" if reasons else "eligible_for_confirmation",
                        "reasons": sorted(set(reasons))})
    if not candidates:
        choices.append({"candidate_index": None, "proposed_value": None,
                        "current_value": catalogue["field"] if catalogue else None,
                        "field_status": state["status"], "status": "blocked",
                        "mapping_representable": False, "reasons": ["no_candidate_value"],
                        "supporting_sources": [], "reviews": relevant})

    blocked_sections = {s: snapshot[s] for s in ("financial", "deadlines", "academic", "language",
                                                  "professional", "documents", "application", "study_options")}
    comparison_state = _json({"candidate_id": candidate_id, "linkage": linkage, "match": match,
                              "freshness_policy_days": max_age_days,
                              "catalogue": catalogue, "reviews": reviews})
    fingerprint = sha256(json.dumps(comparison_state, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode("utf-8")).hexdigest()
    return _json({"contract": "promotion_preview_v1", "candidate_id": candidate_id,
                  "generated_at": now, "freshness_policy_days": max_age_days,
                  "identity_ok": identity_ok, "stored_linkage": linkage, "current_match": match,
                  "catalogue": catalogue, "snapshot": snapshot, "reviews": reviews,
                  "mappings": [{"source_field": "program.field", "target_field": "programs.field", "choices": choices}],
                  "unmapped_records": blocked_sections, "can_promote": False,
                  "unmapped_reason": "No safe mapping implemented for these scoped records; no promotion permitted.",
                  "eligible_for_confirmation": any(c["status"] == "eligible_for_confirmation" for c in choices),
                  "limitations": ["Operator identity is not authenticated; source authority is locally attested, not independently verified.",
                                  "Retrieval time is not publication or verification time.",
                                  "Unmapped records cannot be promoted by this preview.",
                                  "Preview is not confirmation; recheck atomically before any future write."],
                  "comparison_state": comparison_state, "state_fingerprint": fingerprint})
