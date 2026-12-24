"""Exported telemetry never carries message text or personal data."""
import logging
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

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


def test_traces_metrics_and_logs_really_leave_the_process():
    """Runs the export setup that is otherwise used only inside Docker, against a stand-in collector."""
    got: dict[str, bytes] = {}

    class Collector(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["content-length"]))
            got[self.path] = got.get(self.path, b"") + (__import__("gzip").decompress(body) if self.headers.get("content-encoding") == "gzip" else body)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_):
            pass
    server = HTTPServer(("127.0.0.1", 0), Collector)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    code = """import logging, time
from ai_agent import telemetry
assert telemetry.setup()
logging.getLogger("studyqa").setLevel(logging.INFO)
span = telemetry.start_turn("c")
logging.getLogger("studyqa.agent").info("hello from sara@example.com")
telemetry.end_turn("c", span, time.monotonic(), route="deterministic", error=None, synthetic=True)
"""
    env = os.environ | {"OTEL_EXPORTER_OTLP_ENDPOINT": f"http://127.0.0.1:{server.server_port}", "APP_VERSION": "t"}
    done = subprocess.run([sys.executable, "-c", code], env=env, cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=60)
    server.shutdown()
    assert done.returncode == 0, done.stderr
    assert b"chat.turn" in got["/v1/traces"] and b"studyqa_turns" in got["/v1/metrics"]
    assert b"hello from <email>" in got["/v1/logs"] and b"sara" not in got["/v1/logs"]
