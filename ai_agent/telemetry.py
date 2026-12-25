"""OpenTelemetry traces, metrics and logs for chat turns, graph nodes, tools and model calls.

Off unless OTEL_EXPORTER_OTLP_ENDPOINT is set. Message text, tool argument values, names and emails
are never recorded: only the attribute names in ALLOWED are exported, and their string values are
scrubbed as a second line of defence.
"""
from __future__ import annotations

import functools
import hashlib
import hmac
import logging
import os
import re
import subprocess
import time
from typing import Any

from opentelemetry import metrics, trace
from opentelemetry.trace import Span, Status, StatusCode

ALLOWED = {
    "session.id", "session.synthetic", "session.scenario", "turn.route", "turn.outcome", "error.code", "error.stage", "node.name",
    "tool.name", "tool.ok", "tool.arg_names", "tool.attempt_repairs", "tool.reused", "fault.injected",
    "llm.model", "llm.stage", "llm.tools_offered", "llm.input_tokens", "llm.output_tokens", "llm.tokens_source",
    "prompt.version", "app.version", "guard.unsupported", "guard.promises", "guard.quarantined", "guard.held", "escalation.reason", "agent.specialists",
}
_SCRUB = (
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "<email>"),
    (re.compile(r"(?<!\w)\+?\d[\d\s().-]{8,}\d(?!\w)"), "<number>"),
    (re.compile(r"(?i)\b(bearer|api[_-]?key|password|token|secret)\b\s*[:=]?\s*\S+"), r"\1 <redacted>"),
    (re.compile(r"(?i)\b(?:postgres(?:ql)?|https?)://[^\s@/]+:[^\s@/]+@\S+"), "<url-with-credentials>"),
)
_tracer = trace.get_tracer("studyqa")
_parents: dict[str, Any] = {}
_instruments: dict[str, Any] = {}
_started = False


def scrub(value: str) -> str:
    for pattern, replacement in _SCRUB:
        value = pattern.sub(replacement, value)
    return value[:200]


def safe(attributes: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for key, value in attributes.items():
        if key not in ALLOWED or value is None:
            continue
        if isinstance(value, (list, tuple, set, frozenset)):
            out[key] = [scrub(str(v)) for v in sorted(value, key=str)][:30]
        else:
            out[key] = scrub(value) if isinstance(value, str) else value
    return out


def session_id(conversation_id: str) -> str:
    """Stable correlation id that cannot be turned back into the conversation id."""
    return hmac.new(os.getenv("SECRET_KEY", "dev").encode(), str(conversation_id).encode(), hashlib.sha256).hexdigest()[:16]


@functools.lru_cache(maxsize=1)
def app_version() -> str:
    if version := os.getenv("APP_VERSION"):
        return version
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=3).stdout.strip() or "dev"
    except (OSError, subprocess.SubprocessError):
        return "dev"


class _ExportLogs(logging.Handler):
    """Sends log lines to the collector, linked to the current trace. The SDK no longer ships such a handler."""

    def __init__(self, provider):
        super().__init__(logging.INFO)
        self._provider = provider

    def emit(self, record: logging.LogRecord) -> None:
        from opentelemetry.context import get_current
        from opentelemetry.logs import LogRecord, SeverityNumber
        level = "ERROR" if record.levelno >= logging.ERROR else "WARN" if record.levelno >= logging.WARNING else "INFO"
        try:
            self._provider.get_logger(record.name).emit(LogRecord(
                timestamp=int(record.created * 1e9), context=get_current(), severity_text=level, severity_number=SeverityNumber[level], body=record.getMessage()))
        except Exception:  # noqa: BLE001 - monitoring must never break an answer
            self.handleError(record)


class _ScrubLogs(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg, record.args = scrub(record.getMessage()), ()
        record.exc_info = record.exc_text = None  # tracebacks can quote user data
        return True


def setup() -> bool:
    """Install exporters once. Returns whether telemetry is enabled."""
    global _started
    if _started or not os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return _started
    from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.logs import set_logger_provider
    from opentelemetry.sdk.logs import LoggerProvider
    from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create({"service.name": os.getenv("OTEL_SERVICE_NAME", "studyqa"), "service.version": app_version()})
    traces = TracerProvider(resource=resource)
    traces.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(traces)
    interval = int(os.getenv("OTEL_METRIC_EXPORT_INTERVAL", "5000"))
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[
        PeriodicExportingMetricReader(OTLPMetricExporter(), export_interval_millis=interval)]))
    logs = LoggerProvider(resource=resource)
    logs.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter()))
    set_logger_provider(logs)
    handler = _ExportLogs(logs)
    handler.addFilter(_ScrubLogs())
    logging.getLogger("studyqa").addHandler(handler)
    _started = True
    return True


def _instrument(kind: str, name: str, unit: str = ""):
    if name not in _instruments:
        meter = metrics.get_meter("studyqa")
        if kind == "counter":
            _instruments[name] = meter.create_counter(name, unit=unit)
        else:
            _instruments[name] = meter.create_histogram(name, unit=unit, explicit_bucket_boundaries_advisory=[
                .05, .1, .25, .5, 1, 2, 5, 10, 20, 30, 60, 120, 240])
    return _instruments[name]


def count(name: str, value: int = 1, **labels: Any) -> None:
    _instrument("counter", name).add(value, {k: v for k, v in labels.items() if v is not None})


def observe(name: str, seconds: float, **labels: Any) -> None:
    _instrument("histogram", name, "s").record(seconds, {k: v for k, v in labels.items() if v is not None})


# ---------------------------------------------------------------- turn / node / child spans
def start_turn(conversation_id: str, **attributes: Any) -> Span:
    """The turn span outlives several event-loop contexts, so nodes find it by conversation."""
    span = _tracer.start_span("chat.turn", attributes=safe({"session.id": session_id(conversation_id), "app.version": app_version()} | attributes))
    _parents[conversation_id] = trace.set_span_in_context(span)
    return span


def end_turn(conversation_id: str, span: Span, started: float, *, route: str, error: dict | None, synthetic: bool) -> None:
    code = (error or {}).get("code")
    outcome = "error" if code else "ok"
    span.set_attributes(safe({"turn.route": route, "turn.outcome": outcome, "error.code": code, "error.stage": (error or {}).get("stage")}))
    if code:
        span.set_status(Status(StatusCode.ERROR, code))
    span.end()
    _parents.pop(conversation_id, None)
    labels = {"route": route, "outcome": outcome, "synthetic": str(synthetic).lower()}
    count("studyqa_turns", **labels, error_code=code or "none")
    observe("studyqa_turn_duration", time.monotonic() - started, **labels)


def node(name: str, fn):
    @functools.wraps(fn)
    async def wrapped(state):
        with _tracer.start_as_current_span(f"node.{name}", context=_parents.get(state.get("conversation_id")),
                                           attributes={"node.name": name}, record_exception=False):
            return await fn(state)
    return wrapped


def child(name: str, seconds: float, *, ok: bool = True, code: str | None = None, **attributes: Any) -> None:
    """Record an already finished operation under the current node span."""
    end = time.time_ns()
    span = _tracer.start_span(name, start_time=end - int(seconds * 1e9), attributes=safe(attributes | {"error.code": code}))
    if not ok:
        span.set_status(Status(StatusCode.ERROR, code or "error"))
    span.end(end_time=end)


def tool_call(name: str, seconds: float, ok: bool, code: str | None, **attributes: Any) -> None:
    child(f"tool.{name}", seconds, ok=ok, code=code, **{"tool.name": name, "tool.ok": ok}, **attributes)
    count("studyqa_tool_calls", tool=name, ok=str(ok).lower(), error_code=code or "none")
    observe("studyqa_tool_duration", seconds, tool=name)


def llm_call(model: str, seconds: float, *, ok: bool, code: str | None = None, input_tokens: int | None = None,
             output_tokens: int | None = None, **attributes: Any) -> None:
    source = "reported" if input_tokens is not None else "unavailable"
    child("llm.chat", seconds, ok=ok, code=code, **{"llm.model": model, "llm.input_tokens": input_tokens,
          "llm.output_tokens": output_tokens, "llm.tokens_source": source}, **attributes)
    count("studyqa_llm_calls", model=model, ok=str(ok).lower(), error_code=code or "none")
    observe("studyqa_llm_duration", seconds, model=model)
    for direction, tokens in (("input", input_tokens), ("output", output_tokens)):
        if tokens:
            count("studyqa_llm_tokens", tokens, model=model, direction=direction)
