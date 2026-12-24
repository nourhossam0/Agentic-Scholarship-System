"""Application tracking, documents, deadlines and sensitive-action authorization."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from mcp_server.errors import AuthorizationFailed, Conflict, NotFound, TransitionNotAllowed
from mcp_server.tools import application_tracking as at


@pytest.fixture
def app(tx_conn, make_student, program_ids):
    sid = make_student()
    res = at.create_application(at.CreateApplicationInput(student_id=sid, program_id=program_ids[0],
                                                          required_documents=["CV", "Transcript", "cv"]))
    return {"sid": sid, "app_id": res["application_id"], "program_id": program_ids[0], "res": res}


def status(app):
    return at.get_application_status(at.ApplicationRef(application_id=app["app_id"], student_id=app["sid"]))


def move(app, new, **kw):
    return at.update_application_status(at.UpdateStatusInput(application_id=app["app_id"], student_id=app["sid"],
                                                             new_status=new, **kw))


def test_create_application(app, tx_conn):
    s = app["res"]
    assert s["created"] and s["status"] == "draft"
    assert [d["document_type"] for d in s["documents"]] == ["CV", "Transcript"]   # case-insensitive dedupe
    assert s["history"][0]["new_status"] == "draft"
    row = tx_conn.execute("SELECT required_documents, completed_documents FROM applications WHERE application_id = %s",
                          (app["app_id"],)).fetchone()
    assert row["required_documents"] == ["CV", "Transcript"] and row["completed_documents"] == []
    assert s["deadline"]["deadline_status"] in {"official", "missing"}   # program 1 has a review with official deadlines


def test_create_application_errors(app, make_student):
    with pytest.raises(Conflict):
        at.create_application(at.CreateApplicationInput(student_id=app["sid"], program_id=app["program_id"]))
    with pytest.raises(NotFound):
        at.create_application(at.CreateApplicationInput(student_id=999_999_999, program_id=app["program_id"]))
    with pytest.raises(NotFound):
        at.create_application(at.CreateApplicationInput(student_id=app["sid"], program_id=999_999_999))
    with pytest.raises(ValidationError):
        at.CreateApplicationInput(student_id=1, program_id=1, verified_deadline=date(2027, 1, 1))   # no source/verifier


def test_ownership_is_enforced(app, make_student):
    other = make_student()
    with pytest.raises(NotFound):
        at.get_application_status(at.ApplicationRef(application_id=app["app_id"], student_id=other))
    with pytest.raises(NotFound):
        at.update_application_status(at.UpdateStatusInput(application_id=app["app_id"], student_id=other, new_status="in_preparation"))
    with pytest.raises(NotFound):
        at.manage_application_documents(at.ManageDocumentsInput(application_id=app["app_id"], student_id=other, operation="list"))


def test_non_sensitive_transitions_and_history(app):
    r = move(app, "in_preparation", note="started")
    assert r["result"] == "updated" and r["old_status"] == "draft"
    r = move(app, "ready_to_submit")
    assert r["warnings"] == ["document 'CV' is not submitted", "document 'Transcript' is not submitted"]
    s = status(app)
    assert [h["new_status"] for h in s["history"]] == ["draft", "in_preparation", "ready_to_submit"]
    assert {x["status"]: x["requires_confirmation"] for x in s["allowed_next_statuses"]}["submitted"] is True


def test_invalid_transitions(app):
    with pytest.raises(TransitionNotAllowed):
        move(app, "admitted")
    with pytest.raises(TransitionNotAllowed):
        move(app, "draft")       # already draft
    with pytest.raises(ValidationError):
        at.UpdateStatusInput(application_id=1, student_id=1, new_status="accepted")


def test_sensitive_change_requires_confirmation(app, tx_conn):
    move(app, "in_preparation"); move(app, "ready_to_submit")
    prep = move(app, "submitted")
    assert prep["result"] == "confirmation_required"
    assert "does not submit" in prep["summary"]
    assert status(app)["status"] == "ready_to_submit"          # nothing changed yet
    assert len(status(app)["pending_confirmations"]) == 1

    stored = tx_conn.execute("SELECT confirmation_code_hash FROM pending_actions WHERE action_id = %s", (prep["action_id"],)).fetchone()
    assert prep["confirmation_code"] not in stored["confirmation_code_hash"]   # only a hash is stored

    done = at.confirm_application_action(at.ConfirmActionInput(action_id=prep["action_id"], student_id=app["sid"],
                                                               confirmation_code=prep["confirmation_code"]))
    assert done["result"] == "executed" and done["new_status"] == "submitted"
    s = status(app)
    assert s["status"] == "submitted" and s["history"][-1]["action_id"] == prep["action_id"]
    with pytest.raises(Conflict):   # single use
        at.confirm_application_action(at.ConfirmActionInput(action_id=prep["action_id"], student_id=app["sid"],
                                                            confirmation_code=prep["confirmation_code"]))


def test_confirmation_authorization_checks(app, make_student, tx_conn, monkeypatch):
    monkeypatch.setenv("MAX_CONFIRMATION_ATTEMPTS", "2")
    prep = move(app, "withdrawn")
    wrong = "000000" if prep["confirmation_code"] != "000000" else "111111"
    other = make_student()
    with pytest.raises(AuthorizationFailed):     # another student cannot confirm
        at.confirm_application_action(at.ConfirmActionInput(action_id=prep["action_id"], student_id=other,
                                                            confirmation_code=prep["confirmation_code"]))
    with pytest.raises(AuthorizationFailed) as e:
        at.confirm_application_action(at.ConfirmActionInput(action_id=prep["action_id"], student_id=app["sid"], confirmation_code=wrong))
    assert e.value.details["attempts_left"] == 1
    with pytest.raises(AuthorizationFailed, match="Too many"):
        at.confirm_application_action(at.ConfirmActionInput(action_id=prep["action_id"], student_id=app["sid"], confirmation_code=wrong))
    with pytest.raises(Conflict):                # cancelled now, even with the right code
        at.confirm_application_action(at.ConfirmActionInput(action_id=prep["action_id"], student_id=app["sid"],
                                                            confirmation_code=prep["confirmation_code"]))
    assert status(app)["status"] == "draft"
    with pytest.raises(ValidationError):
        at.ConfirmActionInput(action_id="x", student_id=1, confirmation_code="12ab56")


def test_expired_and_stale_and_cancelled_actions(app, tx_conn):
    prep = move(app, "withdrawn")
    tx_conn.execute("UPDATE pending_actions SET created_at = now() - interval '2 hours', expires_at = now() - interval '1 hour' "
                    "WHERE action_id = %s", (prep["action_id"],))
    with pytest.raises(Conflict, match="expired"):
        at.confirm_application_action(at.ConfirmActionInput(action_id=prep["action_id"], student_id=app["sid"],
                                                            confirmation_code=prep["confirmation_code"]))
    stale = move(app, "withdrawn")
    move(app, "in_preparation")                  # state changes after preparation
    with pytest.raises(Conflict, match="changed"):
        at.confirm_application_action(at.ConfirmActionInput(action_id=stale["action_id"], student_id=app["sid"],
                                                            confirmation_code=stale["confirmation_code"]))
    c = move(app, "withdrawn")
    assert at.cancel_application_action(at.CancelActionInput(action_id=c["action_id"], student_id=app["sid"]))["result"] == "cancelled"
    assert status(app)["status"] == "in_preparation"


def test_code_not_returned_when_delivery_none(app, monkeypatch):
    monkeypatch.setenv("CONFIRMATION_CODE_DELIVERY", "none")
    prep = move(app, "withdrawn")
    assert "confirmation_code" not in prep and prep["result"] == "confirmation_required"


def test_documents_lifecycle(app, tx_conn):
    def doc(op, dtype="CV", **kw):
        return at.manage_application_documents(at.ManageDocumentsInput(application_id=app["app_id"], student_id=app["sid"],
                                                                       operation=op, document_type=dtype, **kw))
    with pytest.raises(TransitionNotAllowed):
        doc("mark_verified", verified_by="advisor")             # not submitted yet
    r = doc("mark_submitted", file_reference="https://drive.example/cv.pdf")
    assert "did not receive" in r["note"]
    r = doc("mark_verified", verified_by="advisor:sara")
    assert "did not inspect" in r["note"]
    doc("waive", dtype="Transcript")
    doc("add_required", dtype="Motivation letter")
    with pytest.raises(Conflict):
        doc("add_required", dtype="motivation LETTER")
    with pytest.raises(NotFound):
        doc("mark_submitted", dtype="Passport", file_reference="x")
    with pytest.raises(ValidationError):
        at.ManageDocumentsInput(application_id=1, student_id=1, operation="mark_submitted", document_type="CV")   # no file_reference
    listed = at.manage_application_documents(at.ManageDocumentsInput(application_id=app["app_id"], student_id=app["sid"], operation="list"))
    assert {d["document_type"]: d["status"] for d in listed["documents"]} == {"CV": "verified", "Transcript": "waived",
                                                                              "Motivation letter": "required"}
    row = tx_conn.execute("SELECT required_documents, completed_documents FROM applications WHERE application_id = %s",
                          (app["app_id"],)).fetchone()
    assert row["required_documents"] == ["CV", "Motivation letter"] and row["completed_documents"] == ["CV"]


def test_deadlines_verified_estimated_missing(tx_conn, make_student):
    tx_conn.execute("DELETE FROM program_reviews")   # programs that nobody reviewed keep their estimated date
    sid = make_student()
    with_dl = tx_conn.execute("SELECT program_id FROM programs WHERE application_deadline IS NOT NULL ORDER BY program_id LIMIT 2").fetchall()
    no_dl = tx_conn.execute("SELECT program_id FROM programs WHERE application_deadline IS NULL ORDER BY program_id LIMIT 1").fetchone()
    verified_date = date.today() + timedelta(days=30)
    at.create_application(at.CreateApplicationInput(student_id=sid, program_id=with_dl[0]["program_id"], verified_deadline=verified_date,
                                                    deadline_source_url="https://uni.example/apply", deadline_verified_by="student"))
    at.create_application(at.CreateApplicationInput(student_id=sid, program_id=with_dl[1]["program_id"]))
    at.create_application(at.CreateApplicationInput(student_id=sid, program_id=no_dl["program_id"]))
    r = at.get_application_deadlines(at.DeadlinesInput(student_id=sid))
    assert r["counts"] == {"verified": 1, "official": 0, "estimated": 1, "missing": 1}
    v = next(d for d in r["deadlines"] if d["deadline_status"] == "verified")
    assert v["deadline"] == verified_date.isoformat() and v["days_remaining"] == 30
    assert r["deadlines"][-1]["deadline_status"] == "missing"     # unknown deadlines last
    r = at.get_application_deadlines(at.DeadlinesInput(student_id=sid, within_days=31))
    assert all(d["deadline_status"] != "estimated" or 0 <= d["days_remaining"] <= 31 for d in r["deadlines"])
    with pytest.raises(NotFound):
        at.get_application_deadlines(at.DeadlinesInput(student_id=999_999_999))
    empty = at.get_application_deadlines(at.DeadlinesInput(student_id=make_student()))
    assert empty["deadlines"] == [] and empty["notes"]


def test_no_test_data_leaks(tx_conn):
    """Another session must not see anything written inside the test transaction."""
    import psycopg
    from mcp_server.config import get_settings
    tx_conn.execute("INSERT INTO students (name, email) VALUES ('Leak Check', 'leak-check@example.test')")
    with psycopg.connect(get_settings().database_url) as other:
        assert other.execute("SELECT count(*) FROM students WHERE email = 'leak-check@example.test'").fetchone()[0] == 0
