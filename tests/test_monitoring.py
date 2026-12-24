"""Simulator determinism, drift statistics and generated Grafana files (no running stack needed)."""
from __future__ import annotations

import json
import re

import pytest

from ai_agent import intent
from monitoring import build_grafana, ops
from simulator.scenarios import FAULTS, generate


def test_simulator_is_reproducible_and_covers_every_fault():
    first, second = generate(300, 7), generate(300, 7)
    assert [s.turns for s in first] == [s.turns for s in second] and len(first) == 300
    assert {s.fault.split(":")[0] for s in first if s.fault} == set(FAULTS)
    assert sum(bool(s.fault) for s in first) == 60
    assert not any(s.route == "model" for s in first)
    assert sum(s.route == "model" for s in generate(300, 7, model_sessions=15)) == 15
    assert [s.turns for s in generate(300, 8)] != [s.turns for s in first]


def test_deterministic_sessions_never_need_the_model():
    for s in generate(300, 7):
        if s.route == "deterministic":
            assert intent.scholarship_plan(s.turns[0]) or intent.search_plan(s.turns[0], None), s.turns[0]


def test_psi_and_ks():
    base = {"search": 60, "eligibility": 15, "scholarship": 25}
    assert ops.psi(base, {k: v * 3 for k, v in base.items()}) == 0
    assert ops.psi(base, {"search": 15, "eligibility": 10, "scholarship": 75}) > .25
    assert ops.ks({"0.5": 5, "1": 10, "inf": 10}, {"0.5": 5, "1": 10, "inf": 10}) == 0
    assert ops.ks({"0.5": 10, "inf": 10}, {"0.5": 0, "inf": 10}) == 1
    with pytest.raises(ValueError):
        ops.psi(base, {})


def test_shifted_traffic_crosses_the_alert_limit():
    counts = {}
    for mix in ("normal", "shifted"):
        labels = [intent.topic(t)[0] for s in generate(300, 7, mix=mix, fault_share=0) for t in s.turns]
        counts[mix] = {c: labels.count(c) for c in set(labels)}
    other = [intent.topic(t)[0] for s in generate(300, 8, fault_share=0) for t in s.turns]
    assert ops.psi(counts["normal"], counts["shifted"]) > .25
    assert ops.psi(counts["normal"], {c: other.count(c) for c in set(other)}) < .1


def test_grafana_files_match_their_source():
    for name, text in build_grafana.build().items():
        assert json.loads((build_grafana.OUT / name).read_text(encoding="utf-8")) == json.loads(text), "run monitoring/build_grafana.py"


def test_dashboards_only_use_metrics_the_app_emits():
    code = "".join((ops.ROOT / p).read_text(encoding="utf-8") for p in ("ai_agent/telemetry.py", "ai_agent/graph.py", "ai_agent/agent.py", "monitoring/ops.py"))
    used = set(re.findall(r"studyqa_[a-z_]+", "".join(build_grafana.build().values())))
    for metric in used:
        assert '"' + re.sub(r"(_total|_seconds_bucket)$", "", metric) + '"' in code, metric


def test_topic_labels_are_coarse():
    assert intent.topic("Which scholarships am I eligible for? I am Sara") == ("scholarship", "en")
    assert intent.topic("عايز ماجستير")[1] == "ar"
