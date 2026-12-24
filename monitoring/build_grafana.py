"""Source of the Grafana dashboard and alert rules. Run after editing: python monitoring/build_grafana.py"""
from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).with_name("grafana")
PROM, TEMPO, LOKI = ({"type": t, "uid": t} for t in ("prometheus", "tempo", "loki"))
W = "[$__rate_interval]"

ALERTS = {
    # uid: (title, PromQL value, threshold, unit in words, what to do)
    "studyqa-tool-errors": (
        "Tool error rate above 10%",
        "sum(increase(studyqa_tool_calls_total{ok=\"false\"}[2m])) / clamp_min(sum(increase(studyqa_tool_calls_total[2m])), 1)", .10,
        "share of tool calls that failed in 2 minutes",
        "Open Tempo, filter status=error, and read tool.name and error.code. Check the MCP server and the database."),
    "studyqa-slow-tools": (
        "Slow answers without a model (p95 above 5 s)",
        "histogram_quantile(0.95, sum by (le) (rate(studyqa_turn_duration_seconds_bucket{route=\"deterministic\"}[2m])))", 5,
        "p95 seconds for deterministic turns",
        "Compare the tool.* spans in a slow trace. A slow tool points to the database; a gap points to the host."),
    "studyqa-model-unavailable": (
        "Language model unavailable",
        "sum(increase(studyqa_llm_calls_total{ok=\"false\"}[2m]))", 3,
        "failed model calls in 2 minutes",
        "Check LLM_BASE_URL, the key and the provider quota. Plain searches keep working without a model."),
    "studyqa-drift": (
        "Request mix has drifted (PSI above 0.25)",
        "max(last_over_time(studyqa_drift_psi[10m]))", .25,
        "population stability index against the baseline window",
        "Read the drift report, export the new requests, and add cases to the evaluation set."),
}


def target(expr: str, legend: str = "") -> dict:
    return {"datasource": PROM, "expr": expr, "legendFormat": legend, "refId": "A"}


def panels() -> list[dict]:
    out, state = [], {"x": 0, "y": 0, "row": 0}

    def add(title: str, kind: str, width: int, height: int, targets: list[dict], unit: str = "short", desc: str = "", **options) -> None:
        if state["x"] + width > 24:
            state.update(x=0, y=state["y"] + state["row"], row=0)
        for i, t in enumerate(targets):
            t["refId"] = chr(65 + i)
        defaults = {"unit": unit, **options.pop("defaults", {})}
        out.append({"id": len(out) + 1, "title": title, "description": desc, "type": kind, "targets": targets,
                    "datasource": targets[0]["datasource"] if targets else PROM, "options": options,
                    "gridPos": {"x": state["x"], "y": state["y"], "w": width, "h": height},
                    "fieldConfig": {"defaults": defaults, "overrides": []}})
        state.update(x=state["x"] + width, row=max(state["row"], height))

    limit = lambda warn: {"thresholds": {"mode": "absolute", "steps": [{"color": "green", "value": None}, {"color": "red", "value": warn}]}}  # noqa: E731
    last = {"reduceOptions": {"calcs": ["lastNotNull"]}}
    R = "[$__range]"
    add("Chat turns", "stat", 4, 4, [target(f"sum(increase(studyqa_turns_total{R}))")], **last, defaults={"decimals": 0})
    add("Turns that failed", "stat", 4, 4, [target(f'sum(increase(studyqa_turns_total{{outcome="error"}}{R})) / sum(increase(studyqa_turns_total{R}))')],
        "percentunit", "Includes faults injected on purpose.", **last, defaults=limit(.3))
    add("p95 without a model", "stat", 4, 4, [target(f'histogram_quantile(0.95, sum by (le) (rate(studyqa_turn_duration_seconds_bucket{{route="deterministic"}}{R})))')], "s", **last, defaults=limit(5))
    add("p95 with a model", "stat", 4, 4, [target(f'histogram_quantile(0.95, sum by (le) (rate(studyqa_turn_duration_seconds_bucket{{route="model"}}{R})))')], "s", **last, defaults=limit(45))
    add("Model tokens", "stat", 4, 4, [target(f"sum(increase(studyqa_llm_tokens_total{R}))")], **last, defaults={"decimals": 0})
    add("Request drift (PSI)", "stat", 4, 4, [target("max(last_over_time(studyqa_drift_psi[1h]))")], "none", "0.1 is a small shift, 0.25 is a large one.", **last, defaults=limit(.25))
    add("Turns per second by outcome", "timeseries", 12, 8, [target(f"sum by (route, outcome) (rate(studyqa_turns_total{W}))", "{{route}} · {{outcome}}")], "ops")
    add("Turn duration", "timeseries", 12, 8, [target(f"histogram_quantile({q}, sum by (le, route) (rate(studyqa_turn_duration_seconds_bucket{W})))", f"p{int(q * 100)} {{{{route}}}}") for q in (.5, .95)], "s")
    add("Tool calls that failed, by tool", "timeseries", 12, 8, [target(f'sum by (tool, error_code) (rate(studyqa_tool_calls_total{{ok="false"}}{W}))', "{{tool}} · {{error_code}}")], "ops")
    add("Tool duration p95, by tool", "timeseries", 12, 8, [target(f"histogram_quantile(0.95, sum by (le, tool) (rate(studyqa_tool_duration_seconds_bucket{W})))", "{{tool}}")], "s")
    add("Model calls by result", "timeseries", 8, 8, [target(f"sum by (model, error_code) (rate(studyqa_llm_calls_total{W}))", "{{model}} · {{error_code}}")], "ops")
    add("Model tokens per minute", "timeseries", 8, 8, [target(f"60 * sum by (direction) (rate(studyqa_llm_tokens_total{W}))", "{{direction}}")])
    add("Guard blocks and escalations", "timeseries", 8, 8, [target(f"sum by (guard) (increase(studyqa_guard_rejections_total{W}))", "guard {{guard}}"),
        target(f"sum by (reason) (increase(studyqa_escalations_total{W}))", "escalated {{reason}}")])
    add("What students ask for", "timeseries", 12, 8, [target(f"sum by (category) (rate(studyqa_requests_total{W}))", "{{category}}")], "ops")
    add("Alerts", "alertlist", 12, 8, [], stateFilter={"firing": True, "pending": True, "normal": True, "error": True, "noData": True}, alertName="", viewMode="list", groupMode="default", sortOrder=1, maxItems=20)
    add("Failed turns (open one to see its spans)", "table", 24, 9, [{"datasource": TEMPO, "queryType": "traceql", "query": '{resource.service.name="studyqa" && name="chat.turn" && status=error}', "limit": 20, "tableType": "traces", "refId": "A"}])
    add("Application log", "logs", 24, 9, [{"datasource": LOKI, "expr": '{service_name="studyqa"}', "refId": "A"}], showTime=True, wrapLogMessage=True)
    return out


def alert(uid: str, title: str, expr: str, threshold: float, meaning: str, action: str) -> dict:
    return {
        "uid": uid, "title": title, "condition": "over", "for": "20s", "noDataState": "OK", "execErrState": "Error",
        "labels": {"service": "studyqa"},
        "annotations": {"summary": f"{meaning}: {{{{ $values.value.Value }}}} (limit {threshold:g})", "runbook": action},
        "data": [
            {"refId": "value", "relativeTimeRange": {"from": 600, "to": 0}, "datasourceUid": "prometheus",
             "model": {"refId": "value", "expr": expr, "instant": True, "datasource": PROM}},
            {"refId": "over", "datasourceUid": "__expr__", "model": {
                "refId": "over", "type": "threshold", "expression": "value", "datasource": {"type": "__expr__", "uid": "__expr__"},
                "conditions": [{"evaluator": {"type": "gt", "params": [threshold]}}]}},
        ],
    }


def build() -> dict[str, str]:
    dashboard = {"uid": "studyqa", "title": "StudyQA agent", "schemaVersion": 39, "timezone": "browser", "refresh": "10s",
                 "time": {"from": "now-30m", "to": "now"}, "panels": panels()}
    rules = {"apiVersion": 1, "groups": [{"orgId": 1, "name": "studyqa", "folder": "StudyQA", "interval": "10s",
                                         "rules": [alert(uid, *spec) for uid, spec in ALERTS.items()]}]}
    # JSON is valid YAML, so Grafana reads the alert file as is.
    return {"studyqa.json": json.dumps(dashboard, indent=1) + "\n", "alerts.yaml": json.dumps(rules, indent=1) + "\n"}


if __name__ == "__main__":
    for name, text in build().items():
        (OUT / name).write_text(text, encoding="utf-8", newline="\n")
        print(OUT / name)
