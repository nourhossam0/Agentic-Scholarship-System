"""Application tracking: create, read, update status (with confirmation for sensitive changes),
documents and deadlines.

Nothing here contacts a university. "submitted" records that the STUDENT submitted the application
themselves; the system never submits anything.

Authorization: every call names the acting student_id and may only touch that student's
applications. Over stdio there is no transport-level authentication, so the student_id is asserted
by the client; sensitive changes therefore also need a one-time confirmation code (see
pending_actions and CONFIRMATION_CODE_DELIVERY).

Tables: applications, application_status_history, application_documents, pending_actions,
programs, universities, students.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..config import get_settings
from ..costs import groups_for
from ..db import get_connection
from ..errors import AdmissionError, AuthorizationFailed, Conflict, InvalidInput, NotFound, TransitionNotAllowed
from ..readiness import DEADLINE, DEADLINE_JOIN

STATUSES = ["draft", "in_preparation", "ready_to_submit", "submitted", "under_review", "interview",
            "admitted", "waitlisted", "rejected", "withdrawn", "enrolled"]
ApplicationStatus = Literal["draft", "in_preparation", "ready_to_submit", "submitted", "under_review", "interview",
                            "admitted", "waitlisted", "rejected", "withdrawn", "enrolled"]
TRANSITIONS: dict[str, set[str]] = {
    "draft": {"in_preparation", "withdrawn"},
    "in_preparation": {"draft", "ready_to_submit", "withdrawn"},
    "ready_to_submit": {"in_preparation", "submitted", "withdrawn"},
    "submitted": {"under_review", "interview", "admitted", "waitlisted", "rejected", "withdrawn"},
    "under_review": {"interview", "admitted", "waitlisted", "rejected", "withdrawn"},
    "interview": {"under_review", "admitted", "waitlisted", "rejected", "withdrawn"},
    "waitlisted": {"admitted", "rejected", "withdrawn"},
    "admitted": {"enrolled", "withdrawn"},
    "rejected": set(), "withdrawn": set(), "enrolled": set(),
}
# Changes the student must explicitly confirm: recording a submission, and every terminal state.
SENSITIVE = {"submitted", "withdrawn", "rejected", "enrolled"}
DOC_STATUSES = ["required", "submitted", "verified", "rejected", "waived"]


# ---------------------------------------------------------------------------- inputs / outputs
class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateApplicationInput(_Base):
    student_id: int = Field(..., gt=0)
    program_id: int = Field(..., gt=0)
    required_documents: list[str] = Field(default_factory=list, description="Document types to track, e.g. ['CV', 'Transcript']")
    notes: str | None = None
    verified_deadline: date | None = Field(None, description="Deadline confirmed by a person on the official program page")
    deadline_source_url: str | None = Field(None, description="Official page the verified_deadline was read from")
    deadline_verified_by: str | None = Field(None, description="Who checked it, e.g. 'student' or an advisor's name")

    @field_validator("required_documents")
    @classmethod
    def _docs(cls, v):
        out = []
        for d in v:
            d = " ".join(d.split())
            if not d:
                raise ValueError("document types must not be empty")
            if d.lower() not in [o.lower() for o in out]:
                out.append(d)
        return out

    @model_validator(mode="after")
    def _deadline(self):
        given = [self.verified_deadline is not None, bool(self.deadline_source_url), bool(self.deadline_verified_by)]
        if any(given) and not all(given):
            raise ValueError("verified_deadline, deadline_source_url and deadline_verified_by must be given together")
        if self.deadline_source_url and not self.deadline_source_url.startswith(("http://", "https://")):
            raise ValueError("deadline_source_url must be an http(s) URL")
        return self


class ApplicationRef(_Base):
    application_id: int = Field(..., gt=0)
    student_id: int = Field(..., gt=0, description="Acting student; must own the application")


class UpdateStatusInput(ApplicationRef):
    new_status: ApplicationStatus
    note: str | None = None
    actor: str | None = Field(None, description="Who requests the change (default 'student:<id>')")


class ConfirmActionInput(_Base):
    action_id: str = Field(..., description="action_id returned when the change was prepared")
    student_id: int = Field(..., gt=0)
    confirmation_code: str = Field(..., min_length=6, max_length=6, pattern=r"^\d{6}$")


class CancelActionInput(_Base):
    action_id: str
    student_id: int = Field(..., gt=0)


class ManageDocumentsInput(ApplicationRef):
    operation: Literal["list", "add_required", "mark_submitted", "mark_verified", "mark_rejected", "waive"]
    document_type: str | None = Field(None, description="Required for every operation except 'list'")
    file_reference: str | None = Field(None, description="Where the submitted file is (path, URL, document-system id). Required for mark_submitted")
    verified_by: str | None = Field(None, description="Person who checked the document. Required for mark_verified")
    notes: str | None = None

    @model_validator(mode="after")
    def _check(self):
        if self.operation != "list" and not (self.document_type and self.document_type.strip()):
            raise ValueError(f"document_type is required for '{self.operation}'")
        if self.operation == "mark_submitted" and not (self.file_reference and self.file_reference.strip()):
            raise ValueError("file_reference is required for mark_submitted: a document is only recorded as submitted when its location is known")
        if self.operation == "mark_verified" and not (self.verified_by and self.verified_by.strip()):
            raise ValueError("verified_by is required for mark_verified")
        if self.document_type:
            self.document_type = " ".join(self.document_type.split())
        return self


class DeadlinesInput(_Base):
    student_id: int = Field(..., gt=0)
    application_id: int | None = Field(None, gt=0, description="Limit to one application")
    within_days: int | None = Field(None, ge=0, le=730, description="Only deadlines in the next N days (unknown deadlines are still listed)")
    include_closed: bool = Field(False, description="Include rejected/withdrawn/enrolled applications")


# ---------------------------------------------------------------------------- helpers
def _iso(v):
    return v.isoformat() if v is not None else None


def _groups(conn, student_id: int) -> list[str]:
    row = conn.execute("SELECT nationality FROM students WHERE student_id = %s", (student_id,)).fetchone()
    return groups_for(row["nationality"] if row else None)


def _own_application(conn, application_id: int, student_id: int, lock: bool = False) -> dict:
    row = conn.execute(
        f"""SELECT a.*, p.name AS program_name, {DEADLINE} AS program_deadline, review.official_url AS review_url,
                   coalesce(review.official_url, p.program_url) AS program_url,
                   p.source_url AS program_source_url, u.name AS university
            FROM applications a JOIN programs p USING (program_id) JOIN universities u USING (university_id)
                LEFT JOIN program_reviews review ON review.program_id = p.program_id {DEADLINE_JOIN}
            WHERE a.application_id = %(application)s {'FOR UPDATE OF a' if lock else ''}""",
        {"application": application_id, "groups": _groups(conn, student_id)}).fetchone()
    # Same error for "missing" and "someone else's" so application ids cannot be probed.
    if row is None or row["student_id"] != student_id:
        raise NotFound(f"Application {application_id} was not found for student {student_id}.",
                       application_id=application_id, student_id=student_id)
    return row


def _deadline_info(row: dict) -> dict:
    if row.get("deadline_verified_at") and row.get("application_deadline"):
        dl, kind = row["application_deadline"], "verified"
        source = {"url": row["deadline_source_url"], "verified_by": row["deadline_verified_by"],
                  "verified_at": _iso(row["deadline_verified_at"])}
    elif row.get("program_deadline") and row.get("review_url"):
        dl, kind = row["program_deadline"], "official"
        source = {"url": row["review_url"], "note": "Next deadline on the university's page. Confirm the year and your group of applicants there."}
    elif row.get("program_deadline"):
        dl, kind = row["program_deadline"], "estimated"
        source = {"url": row.get("program_source_url"),
                  "note": "From the programs table (imported from StudyQA, an aggregator). Not confirmed on the official page."}
    else:
        return {"deadline": None, "deadline_status": "missing", "days_remaining": None, "passed": None,
                "source": {"note": "No deadline is recorded for this program or application."}}
    days = (dl - date.today()).days
    return {"deadline": dl.isoformat(), "deadline_status": kind, "days_remaining": days, "passed": days < 0, "source": source}


def _sync_document_arrays(conn, application_id: int) -> None:
    """Keep the legacy applications.required_documents / completed_documents jsonb in step."""
    docs = conn.execute("SELECT document_type, status FROM application_documents WHERE application_id = %s ORDER BY document_id",
                        (application_id,)).fetchall()
    required = [d["document_type"] for d in docs if d["status"] != "waived"]
    completed = [d["document_type"] for d in docs if d["status"] in ("submitted", "verified")]
    conn.execute("UPDATE applications SET required_documents = %s, completed_documents = %s, updated_at = now() WHERE application_id = %s",
                 (Jsonb(required), Jsonb(completed), application_id))


def _documents(conn, application_id: int) -> list[dict]:
    rows = conn.execute(
        """SELECT document_id, document_type, status, file_reference, notes, submitted_at, verified_at, verified_by, updated_at
           FROM application_documents WHERE application_id = %s ORDER BY document_id""", (application_id,)).fetchall()
    return [{**r, **{k: _iso(r[k]) for k in ("submitted_at", "verified_at", "updated_at")}} for r in rows]


def _code_hash(action_id: str, code: str) -> str:
    return hashlib.sha256(f"{action_id}:{code}".encode()).hexdigest()


def _apply_status(conn, app: dict, new_status: str, actor: str, note: str | None, action_id: str | None) -> None:
    conn.execute("UPDATE applications SET status = %s, updated_at = now() WHERE application_id = %s",
                 (new_status, app["application_id"]))
    conn.execute(
        """INSERT INTO application_status_history (application_id, old_status, new_status, changed_by, note, action_id)
           VALUES (%s, %s, %s, %s, %s, %s)""", (app["application_id"], app["status"], new_status, actor, note, action_id))


def _check_transition(current: str, new: str) -> None:
    if new == current:
        raise TransitionNotAllowed(f"The application is already '{current}'.", current_status=current)
    if new not in TRANSITIONS.get(current, set()):
        raise TransitionNotAllowed(f"Cannot change status from '{current}' to '{new}'.", current_status=current,
                                   allowed=sorted(TRANSITIONS.get(current, set())))


def _ready_problems(conn, application_id: int) -> list[str]:
    pending = conn.execute(
        "SELECT document_type FROM application_documents WHERE application_id = %s AND status IN ('required', 'rejected') ORDER BY document_id",
        (application_id,)).fetchall()
    return [f"document '{r['document_type']}' is not submitted" for r in pending]


# ---------------------------------------------------------------------------- tools
def create_application(p: CreateApplicationInput) -> dict:
    with get_connection() as conn:
        if not conn.execute("SELECT 1 FROM students WHERE student_id = %s", (p.student_id,)).fetchone():
            raise NotFound(f"Student {p.student_id} does not exist.", student_id=p.student_id)
        if not conn.execute("SELECT 1 FROM programs WHERE program_id = %s", (p.program_id,)).fetchone():
            raise NotFound(f"Program {p.program_id} does not exist.", program_id=p.program_id)
        try:
            with conn.transaction():
                row = conn.execute(
                    """INSERT INTO applications (student_id, program_id, notes, application_deadline, deadline_source_url,
                                                 deadline_verified_by, deadline_verified_at)
                       VALUES (%s, %s, %s, %s, %s, %s, CASE WHEN %s::date IS NULL THEN NULL ELSE now() END)
                       RETURNING application_id""",
                    (p.student_id, p.program_id, p.notes, p.verified_deadline, p.deadline_source_url, p.deadline_verified_by,
                     p.verified_deadline)).fetchone()
        except psycopg.errors.UniqueViolation:
            existing = conn.execute("SELECT application_id FROM applications WHERE student_id = %s AND program_id = %s",
                                    (p.student_id, p.program_id)).fetchone()
            raise Conflict("This student already has an application for this program.",
                           application_id=existing["application_id"] if existing else None) from None
        app_id = row["application_id"]
        conn.execute("""INSERT INTO application_status_history (application_id, old_status, new_status, changed_by, note)
                        VALUES (%s, NULL, 'draft', %s, 'application created')""", (app_id, f"student:{p.student_id}"))
        for d in p.required_documents:
            conn.execute("INSERT INTO application_documents (application_id, document_type) VALUES (%s, %s)", (app_id, d))
        _sync_document_arrays(conn, app_id)
    return get_application_status(ApplicationRef(application_id=app_id, student_id=p.student_id)) | {"created": True}


def get_application_status(p: ApplicationRef) -> dict:
    with get_connection() as conn:
        app = _own_application(conn, p.application_id, p.student_id)
        history = conn.execute(
            """SELECT old_status, new_status, changed_by, note, action_id::text AS action_id, changed_at
               FROM application_status_history WHERE application_id = %s ORDER BY changed_at, history_id""",
            (p.application_id,)).fetchall()
        docs = _documents(conn, p.application_id)
        pending = conn.execute(
            """SELECT action_id::text AS action_id, summary, expires_at FROM pending_actions
               WHERE application_id = %s AND status = 'pending' AND expires_at > now() ORDER BY created_at""",
            (p.application_id,)).fetchall()
    allowed = sorted(TRANSITIONS[app["status"]])
    return {
        "application_id": app["application_id"], "student_id": app["student_id"],
        "program": {"program_id": app["program_id"], "name": app["program_name"], "university": app["university"],
                    "program_url": app["program_url"]},
        "status": app["status"],
        "allowed_next_statuses": [{"status": s, "requires_confirmation": s in SENSITIVE} for s in allowed],
        "deadline": _deadline_info(app),
        "documents": docs,
        "documents_summary": {s: sum(1 for d in docs if d["status"] == s) for s in DOC_STATUSES},
        "notes": app["notes"],
        "history": [{**h, "changed_at": _iso(h["changed_at"])} for h in history],
        "pending_confirmations": [{**x, "expires_at": _iso(x["expires_at"])} for x in pending],
        "created_at": _iso(app["created_at"]), "updated_at": _iso(app["updated_at"]),
    }


def update_application_status(p: UpdateStatusInput) -> dict:
    actor = p.actor or f"student:{p.student_id}"
    s = get_settings()
    with get_connection() as conn:
        app = _own_application(conn, p.application_id, p.student_id, lock=True)
        _check_transition(app["status"], p.new_status)
        warnings = []
        if p.new_status == "ready_to_submit":
            warnings = _ready_problems(conn, p.application_id)
        if p.new_status not in SENSITIVE:
            _apply_status(conn, app, p.new_status, actor, p.note, None)
            return {"result": "updated", "application_id": p.application_id, "old_status": app["status"],
                    "new_status": p.new_status, "warnings": warnings}

        # Sensitive: prepare only. Nothing changes until confirm_application_action succeeds.
        code = f"{secrets.randbelow(10**6):06d}"
        action_id = conn.execute("SELECT gen_random_uuid()::text AS id").fetchone()["id"]
        summary = (f"Change application {p.application_id} ({app['program_name']}, {app['university']}) "
                   f"from '{app['status']}' to '{p.new_status}'.")
        if p.new_status == "submitted":
            summary += " This records that the student submitted the application to the university themselves; the system does not submit it."
            warnings = _ready_problems(conn, p.application_id)
        else:
            summary += " This status is final and cannot be changed afterwards."
        expires = datetime.now(timezone.utc) + timedelta(minutes=s.confirmation_ttl_minutes)
        conn.execute(
            """INSERT INTO pending_actions (action_id, student_id, application_id, action_type, payload, summary,
                                            confirmation_code_hash, expires_at)
               VALUES (%s, %s, %s, 'update_application_status', %s, %s, %s, %s)""",
            (action_id, p.student_id, p.application_id,
             Jsonb({"application_id": p.application_id, "from_status": app["status"], "new_status": p.new_status,
                    "note": p.note, "actor": actor}),
             summary, _code_hash(action_id, code), expires))
    out = {"result": "confirmation_required", "action_id": action_id, "summary": summary,
           "expires_at": expires.isoformat(), "warnings": warnings,
           "next_step": "Show the summary to the student. Only if they explicitly approve, call confirm_application_action "
                        "with action_id, student_id and the 6-digit confirmation code. Call cancel_application_action otherwise."}
    if s.confirmation_code_delivery == "response":
        out["confirmation_code"] = code
        out["confirmation_code_note"] = ("Returned here because CONFIRMATION_CODE_DELIVERY=response (local development). "
                                         "In production set it to 'none' and deliver the code to the student directly.")
    else:
        out["confirmation_code_note"] = "The code is not returned by the tool; it must reach the student through a separate channel."
    return out


def confirm_application_action(p: ConfirmActionInput) -> dict:
    s = get_settings()
    failure: AdmissionError | None = None
    result: dict | None = None
    with get_connection() as conn:
        try:
            act = conn.execute("SELECT * FROM pending_actions WHERE action_id = %s::uuid FOR UPDATE", (p.action_id,)).fetchone()
        except psycopg.errors.InvalidTextRepresentation:
            raise InvalidInput("action_id is not a valid id.", field="action_id") from None
        if act is None or act["student_id"] != p.student_id:
            raise AuthorizationFailed("No pending action with this id for this student.")
        if act["status"] != "pending":
            raise Conflict(f"This action is already {act['status']}.", status=act["status"])
        if act["expires_at"] <= datetime.now(timezone.utc):
            conn.execute("UPDATE pending_actions SET status = 'expired', resolved_at = now() WHERE action_id = %s", (act["action_id"],))
            failure = Conflict("The confirmation window has expired. Prepare the change again.", status="expired")
        elif not hmac.compare_digest(act["confirmation_code_hash"], _code_hash(str(act["action_id"]), p.confirmation_code)):
            attempts = act["failed_attempts"] + 1
            if attempts >= s.max_confirmation_attempts:
                conn.execute("""UPDATE pending_actions SET failed_attempts = %s, status = 'cancelled', resolved_at = now()
                                WHERE action_id = %s""", (attempts, act["action_id"]))
                failure = AuthorizationFailed("Wrong confirmation code. Too many attempts; the action was cancelled.")
            else:
                conn.execute("UPDATE pending_actions SET failed_attempts = %s WHERE action_id = %s", (attempts, act["action_id"]))
                failure = AuthorizationFailed("Wrong confirmation code.", attempts_left=s.max_confirmation_attempts - attempts)
        else:
            payload = act["payload"]
            app = _own_application(conn, payload["application_id"], p.student_id, lock=True)
            if app["status"] != payload["from_status"]:
                conn.execute("UPDATE pending_actions SET status = 'cancelled', resolved_at = now() WHERE action_id = %s", (act["action_id"],))
                failure = Conflict("The application changed after this action was prepared; it was cancelled. Prepare it again.",
                                   expected_status=payload["from_status"], current_status=app["status"])
            else:
                _check_transition(app["status"], payload["new_status"])
                _apply_status(conn, app, payload["new_status"], payload["actor"], payload["note"], str(act["action_id"]))
                conn.execute("UPDATE pending_actions SET status = 'executed', resolved_at = now() WHERE action_id = %s", (act["action_id"],))
                result = {"result": "executed", "action_id": str(act["action_id"]), "application_id": app["application_id"],
                          "old_status": app["status"], "new_status": payload["new_status"]}
    # Raised after commit so attempt counters / expiry are persisted.
    if failure:
        raise failure
    return result


def cancel_application_action(p: CancelActionInput) -> dict:
    with get_connection() as conn:
        try:
            act = conn.execute("SELECT student_id, status FROM pending_actions WHERE action_id = %s::uuid FOR UPDATE", (p.action_id,)).fetchone()
        except psycopg.errors.InvalidTextRepresentation:
            raise InvalidInput("action_id is not a valid id.", field="action_id") from None
        if act is None or act["student_id"] != p.student_id:
            raise AuthorizationFailed("No pending action with this id for this student.")
        if act["status"] != "pending":
            raise Conflict(f"This action is already {act['status']}.", status=act["status"])
        conn.execute("UPDATE pending_actions SET status = 'cancelled', resolved_at = now() WHERE action_id = %s::uuid", (p.action_id,))
    return {"result": "cancelled", "action_id": p.action_id}


def manage_application_documents(p: ManageDocumentsInput) -> dict:
    note = None
    with get_connection() as conn:
        _own_application(conn, p.application_id, p.student_id, lock=p.operation != "list")
        if p.operation == "list":
            return {"application_id": p.application_id, "operation": "list", "documents": _documents(conn, p.application_id)}
        doc = conn.execute("SELECT * FROM application_documents WHERE application_id = %s AND lower(document_type) = lower(%s)",
                           (p.application_id, p.document_type)).fetchone()
        if p.operation == "add_required":
            if doc:
                raise Conflict(f"Document '{p.document_type}' is already tracked (status '{doc['status']}').")
            conn.execute("INSERT INTO application_documents (application_id, document_type, notes) VALUES (%s, %s, %s)",
                         (p.application_id, p.document_type, p.notes))
        else:
            if doc is None:
                raise NotFound(f"Document '{p.document_type}' is not tracked for this application; add it with add_required first.")
            allowed_from = {"mark_submitted": {"required", "rejected", "submitted"}, "mark_verified": {"submitted"},
                            "mark_rejected": {"submitted", "verified"}, "waive": {"required", "rejected"}}[p.operation]
            if doc["status"] not in allowed_from:
                raise TransitionNotAllowed(f"Cannot {p.operation.replace('_', ' ')} a document whose status is '{doc['status']}'.",
                                           allowed_from=sorted(allowed_from))
            if p.operation == "mark_submitted":
                conn.execute("""UPDATE application_documents SET status = 'submitted', file_reference = %s, submitted_at = now(),
                                verified_at = NULL, verified_by = NULL, notes = coalesce(%s, notes), updated_at = now()
                                WHERE document_id = %s""", (p.file_reference.strip(), p.notes, doc["document_id"]))
                ref = Path(p.file_reference.strip())
                local = ref.is_absolute() and ref.exists()
                note = ("Recorded as submitted with the given file reference. The file was found at that local path."
                        if local else "Recorded as submitted with the given file reference. The server did not receive "
                                      "or open the file and has not checked that it exists.")
            elif p.operation == "mark_verified":
                conn.execute("""UPDATE application_documents SET status = 'verified', verified_at = now(), verified_by = %s,
                                notes = coalesce(%s, notes), updated_at = now() WHERE document_id = %s""",
                             (p.verified_by.strip(), p.notes, doc["document_id"]))
                note = f"Recorded as verified by '{p.verified_by.strip()}'. The server itself did not inspect the document."
            elif p.operation == "mark_rejected":
                conn.execute("""UPDATE application_documents SET status = 'rejected', verified_at = NULL, verified_by = NULL,
                                notes = coalesce(%s, notes), updated_at = now() WHERE document_id = %s""", (p.notes, doc["document_id"]))
            else:
                conn.execute("""UPDATE application_documents SET status = 'waived', notes = coalesce(%s, notes), updated_at = now()
                                WHERE document_id = %s""", (p.notes, doc["document_id"]))
        _sync_document_arrays(conn, p.application_id)
        docs = _documents(conn, p.application_id)
    return {"application_id": p.application_id, "operation": p.operation, "document_type": p.document_type,
            "note": note, "documents": docs}


def get_application_deadlines(p: DeadlinesInput) -> dict:
    with get_connection() as conn:
        if not conn.execute("SELECT 1 FROM students WHERE student_id = %s", (p.student_id,)).fetchone():
            raise NotFound(f"Student {p.student_id} does not exist.", student_id=p.student_id)
        if p.application_id:
            _own_application(conn, p.application_id, p.student_id)
        rows = conn.execute(
            f"""SELECT a.application_id, a.status, a.application_deadline, a.deadline_source_url, a.deadline_verified_at,
                      a.deadline_verified_by, p.program_id, p.name AS program_name, {DEADLINE} AS program_deadline, review.official_url AS review_url,
                      p.source_url AS program_source_url, u.name AS university
               FROM applications a JOIN programs p USING (program_id) JOIN universities u USING (university_id)
                   LEFT JOIN program_reviews review ON review.program_id = p.program_id {DEADLINE_JOIN}
               WHERE a.student_id = %(student)s AND (%(application)s::bigint IS NULL OR a.application_id = %(application)s)
                 AND (%(closed)s OR a.status NOT IN ('rejected', 'withdrawn', 'enrolled'))
               ORDER BY a.application_id""",
            {"student": p.student_id, "application": p.application_id, "closed": p.include_closed, "groups": _groups(conn, p.student_id)}).fetchall()
    items = []
    for r in rows:
        info = _deadline_info(r)
        if p.within_days is not None and info["days_remaining"] is not None and not (0 <= info["days_remaining"] <= p.within_days):
            continue
        items.append({"application_id": r["application_id"], "program_id": r["program_id"], "program": r["program_name"],
                      "university": r["university"], "status": r["status"], **info})
    items.sort(key=lambda i: (i["deadline"] is None, i["deadline"] or ""))
    counts = {k: sum(1 for i in items if i["deadline_status"] == k) for k in ("verified", "official", "estimated", "missing")}
    notes = []
    if not rows:
        notes.append("The student has no matching applications.")
    if counts["estimated"]:
        notes.append("'estimated' deadlines come from StudyQA and must be confirmed on the official program page.")
    return {"student_id": p.student_id, "deadlines": items, "counts": counts, "notes": notes}
