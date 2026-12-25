"""Work with the live monitoring stack (Grafana at http://localhost:3000).

python monitoring/ops.py verify                 check that traces, metrics, logs, dashboard and alerts exist
python monitoring/ops.py alerts --watch 300     print and save every alert state change
python monitoring/ops.py history --minutes 60    save the alert changes that Grafana stored
python monitoring/ops.py baseline               save the current request mix as the drift baseline
python monitoring/ops.py drift                  PSI of the recent request mix and KS of turn times against the baseline
python monitoring/ops.py export-failures        turn failed traces into review items for the evaluation set
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
GRAFANA = os.getenv("GRAFANA_URL", "http://127.0.0.1:3000")
OUT = ROOT / "outputs" / "monitoring"
BASELINE = OUT / "drift_baseline.json"
QUEUE = ROOT / "evals" / "review_queue"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get(path: str, **params) -> dict:
    r = httpx.get(GRAFANA + path, params=params, auth=("admin", os.getenv("GRAFANA_PASSWORD", "admin")), timeout=20)
    r.raise_for_status()
    return r.json()


def prom(query: str) -> list[dict]:
    return get("/api/datasources/proxy/uid/prometheus/api/v1/query", query=query)["data"]["result"]


# ------------------------------------------------------------------ drift
def psi(expected: dict[str, float], actual: dict[str, float], floor: float = 1e-3) -> float:
    """Population stability index over categories. Below 0.1 is stable; above 0.25 is a large shift."""
    totals = sum(expected.values()), sum(actual.values())
    if not all(totals):
        raise ValueError("both windows need at least one request")
    score = 0.0
    for key in set(expected) | set(actual):
        e, a = (max(d.get(key, 0) / t, floor) for d, t in zip((expected, actual), totals))
        score += (a - e) * math.log(a / e)
    return round(score, 4)


def ks(expected: dict[str, float], actual: dict[str, float]) -> float:
    """Largest gap between two cumulative histograms with the same bucket limits (binned KS statistic)."""
    keys = sorted(set(expected) | set(actual), key=float)
    totals = max(expected.values(), default=0), max(actual.values(), default=0)
    if not all(totals):
        raise ValueError("both windows need at least one turn")
    return round(max(abs(expected.get(k, 0) / totals[0] - actual.get(k, 0) / totals[1]) for k in keys), 4)


def window(minutes: int) -> dict:
    mix = prom(f"sum by (category) (increase(studyqa_requests_total[{minutes}m]))")
    buckets = prom(f'sum by (le) (increase(studyqa_turn_duration_seconds_bucket{{route="deterministic"}}[{minutes}m]))')
    return {"taken_at": now(), "minutes": minutes, "categories": {r["metric"]["category"]: float(r["value"][1]) for r in mix},
            "duration_buckets": {r["metric"]["le"].replace("+Inf", "inf"): float(r["value"][1]) for r in buckets}}


def publish(value: float) -> None:
    """Send the score to the same stack, so the dashboard and the alert use it."""
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    exporter = OTLPMetricExporter(endpoint=os.getenv("OTLP_METRICS_URL", "http://127.0.0.1:4318/v1/metrics"))
    provider = MeterProvider(resource=Resource.create({"service.name": "studyqa-drift"}), metric_readers=[PeriodicExportingMetricReader(exporter)])
    provider.get_meter("drift").create_gauge("studyqa_drift_psi").set(value)
    provider.force_flush()
    provider.shutdown()


def drift(minutes: int) -> int:
    if not BASELINE.exists():
        print("No baseline yet. Run: python monitoring/ops.py baseline")
        return 2
    base, recent = json.loads(BASELINE.read_text(encoding="utf-8")), window(minutes)
    score = psi(base["categories"], recent["categories"])
    report = {"checked_at": now(), "psi_request_mix": score, "ks_turn_duration": ks(base["duration_buckets"], recent["duration_buckets"]),
              "verdict": "large shift" if score > .25 else "small shift" if score > .1 else "stable", "baseline": base, "recent": recent}
    save("drift", report)
    publish(score)
    print(json.dumps({k: report[k] for k in ("psi_request_mix", "ks_turn_duration", "verdict")}, indent=1))
    return 0


# ------------------------------------------------------------------ alerts
def alert_states() -> dict[str, str]:
    groups = get("/api/prometheus/grafana/api/v1/rules")["data"]["groups"]
    return {r["name"]: r["state"] for g in groups if g["name"] == "studyqa" for r in g["rules"]}


def watch(seconds: int) -> int:
    seen, log, end = {}, [], time.monotonic() + seconds
    while True:
        try:
            states = alert_states()
        except httpx.TransportError:   # one slow answer must not end the recording
            states = {}
        for name, state in states.items():
            if seen.get(name) != state:
                log.append({"at": now(), "alert": name, "from": seen.get(name), "to": state})
                print(f"{log[-1]['at']}  {name}: {seen.get(name) or 'start'} -> {state}", flush=True)
                seen[name] = state
        if time.monotonic() >= end:
            break
        time.sleep(5)
    if seconds:
        save("alerts", {"changes": log})
    return 0


def history(minutes: int) -> int:
    """The alert changes that Grafana stored itself, oldest first."""
    start = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    rows = get("/api/annotations", type="alert", limit=500, **{"from": int(start.timestamp() * 1000)})
    log = [{"at": datetime.fromtimestamp(r["time"] / 1000, timezone.utc).isoformat(timespec="seconds"), "alert": r["alertName"], "from": r["prevState"], "to": r["newState"]}
           for r in sorted(rows, key=lambda r: r["time"]) if r["time"] >= start.timestamp() * 1000]   # Grafana ignores "from" on its own
    for r in log:
        if "Alerting" in (r["from"], r["to"]):
            print(f"{r['at']}  {r['alert']}: {r['from']} -> {r['to']}")
    save("alerts", {"source": "Grafana alert history", "changes": log})
    return 0


# ------------------------------------------------------------------ failed traces -> evaluation set
def export_failures(minutes: int, limit: int, seed: int) -> int:
    end = int(time.time())
    query = '{resource.service.name="studyqa" && name="chat.turn" && status=error} | select(span.session.scenario, span.error.code, span.error.stage, span.fault.injected, span.turn.route)'
    found = get("/api/datasources/proxy/uid/tempo/api/search", q=query, limit=limit, start=end - minutes * 60, end=end).get("traces", [])
    QUEUE.mkdir(parents=True, exist_ok=True)
    written = 0
    for t in found:
        spans = [s for group in t.get("spanSets") or [t.get("spanSet") or {}] for s in group.get("spans", [])]
        tags = {a["key"]: next(iter(a["value"].values())) for s in spans for a in s.get("attributes", [])}
        path = QUEUE / f"{t['traceID']}.json"
        if path.exists():
            continue
        item = {"trace_id": t["traceID"], "exported_at": now(), "duration_ms": t.get("durationMs"), "scenario": tags.get("session.scenario"),
                "error": tags.get("error.code"), "stage": tags.get("error.stage"), "route": tags.get("turn.route"),
                "injected_fault": tags.get("fault.injected"), "messages": synthetic_messages(tags.get("session.scenario"), seed),
                "status": "needs_review",
                "next_step": "Decide the correct behaviour, then add a case to evals/cases or mark this item as not useful."}
        path.write_text(json.dumps(item, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        written += 1
    print(f"{len(found)} failed traces found, {written} new review items in {QUEUE.relative_to(ROOT)}")
    return 0


def synthetic_messages(label: str | None, seed: int) -> list[str] | None:
    """Traces never contain message text. For simulator sessions it is rebuilt from the seed; real students stay private."""
    from simulator.scenarios import generate
    name, _, index = (label or "").rpartition("-")
    if not index.isdigit():
        return None
    newest = sorted((ROOT / "outputs" / "simulator").glob("*-normal.json"))
    run = json.loads(newest[-1].read_text(encoding="utf-8")) if newest else {"sessions": 300, "seed": seed, "fault_share": .2, "by_route": {}}
    models = run["by_route"].get("model", {}).get("sessions", 0)
    sessions = generate(run["sessions"], run["seed"], fault_share=run.get("fault_share", .2), model_sessions=models)
    match = next((s for s in sessions if s.index == int(index) and s.name == name), None)
    return match.turns if match else None


def verify() -> int:
    """Confirm that traces, metrics, logs, the dashboard and the alert rules are all there."""
    def checks() -> dict[str, bool]:
        end = int(time.time())
        def ok(fn) -> bool:  # noqa: ANN001
            try:
                return bool(fn())
            except (httpx.HTTPError, KeyError):
                return False
        return {
            "metrics": ok(lambda: prom("sum(studyqa_turns_total)")),
            "traces": ok(lambda: get("/api/datasources/proxy/uid/tempo/api/search", q='{name="chat.turn"}', start=end - 3600, end=end).get("traces")),
            "logs": ok(lambda: get("/api/datasources/proxy/uid/loki/loki/api/v1/query_range", query='{service_name="studyqa"}', limit=1)["data"]["result"]),
            "dashboard": ok(lambda: get("/api/dashboards/uid/studyqa")["dashboard"]["panels"]),
            "alert rules": ok(lambda: len(alert_states()) >= 3),
        }
    for _ in range(12):
        result = checks()
        if all(result.values()):
            break
        time.sleep(5)
    print(json.dumps(result, indent=1))
    return 0 if all(result.values()) else 1


def save(name: str, data: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{name}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    print("saved:", path.relative_to(ROOT))


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=("verify", "alerts", "history", "baseline", "drift", "export-failures"))
    p.add_argument("--watch", type=int, default=0, help="seconds to keep watching alerts")
    p.add_argument("--minutes", type=int, default=10, help="length of the traffic window")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--seed", type=int, default=7)
    a = p.parse_args()
    if a.command == "verify":
        return verify()
    if a.command == "history":
        return history(a.minutes)
    if a.command == "alerts":
        return watch(a.watch)
    if a.command == "drift":
        return drift(a.minutes)
    if a.command == "export-failures":
        return export_failures(a.minutes, a.limit, a.seed)
    data = window(a.minutes)
    if sum(data["categories"].values()) < 30:
        print("Fewer than 30 requests in the window; run the simulator first.")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    BASELINE.write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(json.dumps(data["categories"], indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
