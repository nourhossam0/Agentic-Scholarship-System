"""Trusted-local, explicitly confirmed promotion of one existing program field.

This module is not an authenticated user interface. The connection's database
role and the local operator must be trusted; source authority is attested.
"""
from __future__ import annotations

from datetime import timedelta
from uuid import UUID, uuid4

from psycopg.pq import TransactionStatus
from psycopg.types.json import Jsonb

from .promotion_preview import MAX_AGE_DAYS, preview_promotion

PREVIEW_LIFETIME = timedelta(minutes=15)


class PromotionBlocked(ValueError):
    """The reviewed operation cannot be safely applied."""


def _idle(conn):
    if conn.autocommit or conn.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("An idle non-autocommit dict-row connection is required")


def _lock_inputs(conn):
    # Also protects against phantom matches and new review rows. These broad
    # locks suit a short local operation, not a multi-user production service.
    conn.execute("SET LOCAL lock_timeout = '5s'")
    conn.execute("""LOCK TABLE universities, programs, research_program_candidates,
                    research_candidate_reviews IN SHARE ROW EXCLUSIVE MODE""")


def _one_choice(preview):
    mappings = preview.get("mappings", [])
    if (not preview.get("identity_ok") or len(mappings) != 1
            or mappings[0].get("source_field") != "program.field"
            or mappings[0].get("target_field") != "programs.field"
            or len(mappings[0].get("choices", [])) != 1):
        raise PromotionBlocked("Preview does not identify one eligible existing program field")
    choice = mappings[0]["choices"][0]
    if choice.get("status") != "eligible_for_confirmation" or not preview.get("eligible_for_confirmation"):
        raise PromotionBlocked("Preview is not eligible")
    if choice["current_value"] == choice["proposed_value"]:
        raise PromotionBlocked("The catalogue already contains this value")
    return choice


def _confirmation(preview_id, preview, choice):
    return {"preview_id": str(preview_id), "candidate_id": preview["candidate_id"],
            "program_id": preview["catalogue"]["program_id"], "field": "field",
            "previous_value": choice["current_value"], "new_value": choice["proposed_value"],
            "state_fingerprint": preview["state_fingerprint"],
            "freshness_policy_days": preview["freshness_policy_days"]}


def _same_confirmation(actual, expected):
    return (isinstance(actual, dict) and actual.keys() == expected.keys()
            and all(type(actual[key]) is type(value) and actual[key] == value
                    for key, value in expected.items()))


def prepare_local_promotion(conn, candidate_id: str, *, max_age_days: int = MAX_AGE_DAYS) -> dict:
    """Persist a specific eligible preview for a human to inspect and confirm.

    Commits its own short transaction on success. No catalogue rows are changed.
    The receipt expires 15 minutes after the database records it.
    """
    _idle(conn)
    with conn.transaction():
        _lock_inputs(conn)
        preview = preview_promotion(conn, candidate_id, max_age_days=max_age_days,
                                    _inside_locked_transaction=True)
        choice = _one_choice(preview)
        preview_id = uuid4()
        row = conn.execute(
            """INSERT INTO research_promotion_previews (preview_id, candidate_id, program_id, preview)
               VALUES (%s, %s, %s, %s) RETURNING created_at""",
            (preview_id, candidate_id, preview["catalogue"]["program_id"], Jsonb(preview)),
        ).fetchone()
        return {"preview_id": str(preview_id), "created_at": row["created_at"].isoformat(),
                "expires_at": (row["created_at"] + PREVIEW_LIFETIME).isoformat(),
                "preview": preview, "confirmation": _confirmation(preview_id, preview, choice)}


def confirm_local_promotion(conn, preview_id: str, *, confirmation: dict,
                            confirmed: bool, operator: str) -> dict:
    """Confirm and atomically apply exactly the saved field change and its audit.

    Owns the whole transaction and commits on success. A retry with the exact
    original confirmation/operator returns the existing audit without rewriting.
    """
    _idle(conn)
    if confirmed is not True or not isinstance(operator, str) or not operator.strip():
        raise PromotionBlocked("Explicit confirmation and an operator name are required")
    try:
        preview_uuid = UUID(str(preview_id))
    except (ValueError, TypeError, AttributeError):
        raise PromotionBlocked("Invalid preview identifier") from None
    with conn.transaction():
        _lock_inputs(conn)
        receipt = conn.execute(
            "SELECT *, clock_timestamp() AS db_now FROM research_promotion_previews WHERE preview_id=%s FOR UPDATE",
            (preview_uuid,),
        ).fetchone()
        if receipt is None:
            raise PromotionBlocked("Preview receipt not found")
        saved = receipt["preview"]
        saved_choice = _one_choice(saved)
        expected = _confirmation(preview_uuid, saved, saved_choice)
        if not _same_confirmation(confirmation, expected):
            raise PromotionBlocked("Confirmation does not describe the exact previewed change")
        previous = conn.execute("SELECT * FROM research_promotion_audit WHERE preview_id=%s", (preview_uuid,)).fetchone()
        if previous:
            if not _same_confirmation(confirmation, previous["confirmation"]) or previous["operator_name"] != operator:
                raise PromotionBlocked("Retry differs from the recorded confirmation")
            return {"status": "already_applied", "audit_id": previous["audit_id"], "preview_id": str(preview_uuid)}
        if receipt["created_at"] > receipt["db_now"] or receipt["db_now"] - receipt["created_at"] > PREVIEW_LIFETIME:
            raise PromotionBlocked("Preview receipt expired")
        current = preview_promotion(conn, receipt["candidate_id"],
                                    max_age_days=saved["freshness_policy_days"],
                                    _inside_locked_transaction=True)
        current_choice = _one_choice(current)
        if (receipt["candidate_id"] != saved["candidate_id"]
                or receipt["program_id"] != saved["catalogue"]["program_id"]
                or _confirmation(preview_uuid, current, current_choice) != expected):
            raise PromotionBlocked("Preview inputs or catalogue state changed")
        row = conn.execute(
            """UPDATE programs SET field=%s WHERE program_id=%s AND field IS NOT DISTINCT FROM %s
               RETURNING program_id""",
            (current_choice["proposed_value"], receipt["program_id"], current_choice["current_value"]),
        ).fetchone()
        if row is None:
            raise PromotionBlocked("Catalogue value changed")
        evidence = {"snapshot": current["snapshot"], "choice": current_choice,
                    "match": current["current_match"], "comparison_state": current["comparison_state"],
                    "freshness_policy_days": current["freshness_policy_days"]}
        audit = conn.execute(
            """INSERT INTO research_promotion_audit
               (preview_id, candidate_id, program_id, field_name, previous_value, new_value,
                operator_name, confirmation, evidence_snapshot)
               VALUES (%s, %s, %s, 'field', %s, %s, %s, %s, %s) RETURNING audit_id""",
            (preview_uuid, receipt["candidate_id"], receipt["program_id"], current_choice["current_value"],
             current_choice["proposed_value"], operator, Jsonb(confirmation), Jsonb(evidence)),
        ).fetchone()
        return {"status": "applied", "audit_id": audit["audit_id"], "preview_id": str(preview_uuid)}
