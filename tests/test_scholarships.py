"""Scholarship data integrity, condition matching and the deterministic chat path."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from ai_agent import intent
from ai_agent.graph import _scholarship_summary
from conftest import requires_db
from mcp_server.countries import country_code
from mcp_server.errors import InvalidInput
from mcp_server.tools import scholarships as sch
from scripts import load_scholarships as loader

DATA = loader.read()
KINDS = {"manual", "completed_bachelor", "english", *sch._NATIONALITY}


def condition(slug: str, kind: str) -> dict:
    record = next(s for s in DATA["scholarships"] if s["slug"] == slug)
    return next(c for c in record["conditions"] if c["kind"] == kind)


def test_every_recorded_fact_has_an_official_source():
    urls = {s["url"] for s in DATA["sources"].values()}
    slugs = [s["slug"] for s in DATA["scholarships"]]
    assert len(slugs) == len(set(slugs)) >= 12
    for s in DATA["scholarships"]:
        assert s["conditions"] and s["cycle_status"] in {"closed", "upcoming", "dated", "rolling", "see_source"}
        assert s["application_deadline"] or s["deadline_note"], s["slug"]
        assert bool(s["confirmed_by"]) == bool(s["confirmed_on"])
        for item in [*s["evidence"].values(), *s["conditions"]]:
            assert item["source_url"] in urls and len(item["excerpt"]) > 5
        assert {c["kind"] for c in s["conditions"]} <= KINDS


@pytest.mark.parametrize("value,code", [("Egyptian", "EG"), ("egypt", "EG"), ("EG", "EG"), ("Nigerian", "NG"), ("UK", "GB"),
                                        ("Türkiye", "TR"), ("Atlantis", None), ("", None), (None, None)])
def test_country_code(value, code):
    assert country_code(value) == code


@pytest.mark.parametrize("nationality,status", [("EG", "met"), ("Egyptian", "met"), ("NG", "not_met"), (None, "unknown"), ("Atlantis", "unknown")])
def test_nationality_rule(nationality, status):
    assert sch._evaluate(condition("fulbright-egypt-masters", "nationality"), {"nationality": nationality}).status == status


def test_list_of_examples_never_rejects():
    assert sch._evaluate(condition("aga-khan-isp", "nationality_examples"), {"nationality": "BR"}).status == "unknown"
    assert sch._evaluate(condition("sheffield-pg-2027", "nationality_or_residence"), {"nationality": "EG"}).status == "unknown"


@pytest.mark.parametrize("scores,status", [({}, "unknown"), ({"ielts_score": 6.5}, "met"), ({"ielts_score": 6}, "not_met"),
                                           ({"ielts_score": 6, "toefl_score": 80}, "met")])
def test_english_rule(scores, status):
    assert sch._evaluate(condition("fulbright-egypt-masters", "english"), scores).status == status


def test_unfinished_degree_is_unknown():
    rule = condition("chevening", "completed_bachelor")
    year = date.today().year
    assert sch._evaluate(rule, {"bachelor_degree": "BSc CS", "graduation_year": year - 1}).status == "met"
    assert sch._evaluate(rule, {"bachelor_degree": "BSc CS", "graduation_year": year + 1}).status == "unknown"
    assert sch._evaluate(rule, {}).status == "unknown"


def test_application_state_follows_the_calendar():
    today = date(2026, 12, 24)
    row = {"cycle_status": "dated", "opens_on": date(2027, 1, 15), "application_deadline": date(2027, 3, 1)}
    assert sch.application_state(row, today) == "not_open_yet"
    assert sch.application_state(row, date(2027, 2, 1)) == "deadline_ahead"
    assert sch.application_state(row, date(2027, 3, 2)) == "closed"
    assert sch.application_state(row | {"cycle_status": "closed"}, today) == "closed"


@pytest.mark.parametrize("text,tool,arguments", [
    ("Find scholarships in Germany", "scholarship_search", {"study_country": "DE"}),
    ("show me master scholarships in the UK please", "scholarship_search", {"study_country": "GB", "degree_level": "Master"}),
    ("Which scholarships am I eligible for?", "scholarship_match", {}),
    ("what scholarships can I apply for in Germany", "scholarship_match", {"study_country": "DE"}),
])
def test_plain_requests_skip_the_model(text, tool, arguments):
    plan = intent.scholarship_plan(text)
    assert plan["tool"] == tool and plan["arguments"] == arguments


@pytest.mark.parametrize("text", ["Find scholarships in Atlantis", "Find scholarships and guarantee I get one",
                                  "find cheap programs in Germany", "Is Chevening worth it?"])
def test_other_requests_go_to_the_model(text):
    assert intent.scholarship_plan(text) is None


def test_model_sees_scholarship_tools_when_asked():
    available = {"program_search", "get_program_details", "scholarship_search", "scholarship_match", "eligibility"}
    assert {"scholarship_search", "scholarship_match"} <= intent.initial_tools("Is there funding for Egyptians?", available)
    assert "scholarship_match" not in intent.initial_tools("Find data science programs", available)


@pytest.fixture
def loaded(tx_conn):
    loader.load(tx_conn)
    return tx_conn


@requires_db
def test_loading_twice_changes_nothing(loaded):
    first = loaded.execute("SELECT count(*) AS n FROM scholarships").fetchone()["n"]
    loader.load(loaded)
    assert loaded.execute("SELECT count(*) AS n FROM scholarships").fetchone()["n"] == first


@requires_db
def test_match_reports_reasons_and_hides_closed(loaded, make_student):
    sid = make_student(nationality="EG", bachelor_degree="BSc Computer Science", graduation_year=2024, ielts_score=7)
    result = sch.match_scholarships(sch.ScholarshipMatchInput(student_id=sid, limit=20))
    by_name = {m.name: m for m in result.matches}
    assert "Fulbright Egyptian Student Program – Master’s Degree" in by_name
    assert all(m.application_state != "closed" for m in result.matches)
    assert any("GREAT" in r["name"] and "Egypt" in r["reasons"][0] for r in result.not_eligible)
    for m in result.matches:
        assert m.verdict != "not_eligible" and m.official_url and m.conditions
        assert (m.verdict == "listed_conditions_met") == all(c.status == "met" for c in m.conditions)
    text = _scholarship_summary("scholarship_match", result.model_dump(mode="json"))
    assert "does not guarantee" in text


@requires_db
def test_named_scholarship_is_assessed_even_when_ruled_out(loaded):
    sid = loaded.execute("SELECT scholarship_id FROM scholarships WHERE slug = 'commonwealth-shared'").fetchone()["scholarship_id"]
    result = sch.match_scholarships(sch.ScholarshipMatchInput(profile={"nationality": "Egyptian"}, scholarship_ids=[sid]))
    assert [m.verdict for m in result.matches] == ["not_eligible"]


@requires_db
def test_search_filters(loaded):
    result = sch.search_scholarships(sch.ScholarshipSearchInput(study_country="UK", nationality="Egyptian", limit=30))
    names = {s.name for s in result.scholarships}
    assert "Masters International Regional Scholarships 2027" in names
    assert "University of Westminster GREAT Scholarship" not in names
    assert result.closed_hidden and json.dumps(result.model_dump(mode="json"))
    with pytest.raises(InvalidInput):
        sch.search_scholarships(sch.ScholarshipSearchInput(study_country="Atlantis"))


@requires_db
def test_unconfirmed_records_are_labelled(loaded):
    result = sch.search_scholarships(sch.ScholarshipSearchInput(query="Chevening", include_closed=True))
    assert result.scholarships[0].human_confirmed is False


@requires_db
def test_matching_reaches_its_target_and_hides_nothing_wrongly():
    from evals import scholarships as measure
    students = json.loads((measure.HERE / "cases" / "scholarship_matching.json").read_text(encoding="utf-8"))["students"]
    rows = [measure.check(s) for s in students]
    shown, wrong = sum(r["shown"] for r in rows), sum(len(r["wrongly_shown"]) for r in rows)
    assert (shown - wrong) / shown >= measure.TARGET
    assert not any(r["wrongly_excluded"] or r["without_official_link"] for r in rows)


def test_named_scholarship_that_is_closed_is_shown_as_closed(loaded):
    result = sch.search_scholarships(sch.ScholarshipSearchInput(query="Chevening"))
    assert result.scholarships and all(s.application_state == "closed" for s in result.scholarships)
    assert "closed" in result.notes[0] and result.closed_hidden == 0
