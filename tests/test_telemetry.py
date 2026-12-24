"""Exported telemetry never carries message text or personal data."""
import logging

from ai_agent import telemetry


def test_only_allowlisted_attributes_are_exported():
    out = telemetry.safe({"tool.name": "program_search", "message.text": "my secret plan", "student.email": "a@b.co", "tool.ok": True})
    assert out == {"tool.name": "program_search", "tool.ok": True}


def test_values_are_scrubbed():
    text = telemetry.scrub("sara@example.com +20 100 123 4567 password: hunter2 postgresql://u:p@host/db")
    for leaked in ("sara", "123 4567", "hunter2", "u:p"):
        assert leaked not in text


def test_session_id_is_not_the_conversation_id():
    conversation = "2f1c7a90-0000-4000-8000-000000000001"
    assert conversation[:8] not in telemetry.session_id(conversation)
    assert telemetry.session_id(conversation) == telemetry.session_id(conversation)


def test_log_filter_drops_tracebacks_and_scrubs():
    record = logging.LogRecord("studyqa", 20, "", 0, "failed for %s", ("x@y.org",), (ValueError, ValueError("pii"), None))
    assert telemetry._ScrubLogs().filter(record)
    assert record.getMessage() == "failed for <email>" and record.exc_info is None
