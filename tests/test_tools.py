"""Business-logic tests for search, profile, eligibility and comparison."""
from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from mcp_server import db
from mcp_server.errors import Conflict, DatabaseUnavailable, InvalidInput, NotFound, UnsupportedFilter
from mcp_server.tools.eligibility import EligibilityInput, _evaluate, check_eligibility
from mcp_server.tools.profile_extraction import StudentProfileInput, extract_profile
from mcp_server.tools.program_comparison import ComparisonInput, compare_programs
from mcp_server.tools.program_search import ProgramSearchInput, search_programs


# ------------------------------------------------------------------ program_search
def test_search_filters(tx_conn):
    r = search_programs(ProgramSearchInput(country="United Kingdom", language="English", limit=100))
    assert r.total_matches > 0
    assert all(p.university.country == "GB" and "en" in p.languages for p in r.programs)
    r = search_programs(ProgramSearchInput(max_tuition=20000, tuition_currency="usd", sort_by="tuition"))
    amounts = [p.tuition_amount for p in r.programs]
    assert all(p.tuition_currency == "USD" for p in r.programs) and amounts == sorted(amounts)
    assert all(a <= 20000 for a in amounts)


def test_search_country_and_field_intersection(tx_conn):
    result = search_programs(ProgramSearchInput(countries=["Germany", "United Kingdom"], field="computer", limit=100))
    assert result.total_matches > 0
    assert result.applied_filters == {"countries": ["DE", "GB"], "field_contains": "computer"}
    assert all(p.university.country in {"DE", "GB"} and
               "computer" in ((p.field or "") + " " + p.name).lower() for p in result.programs)
    single = search_programs(ProgramSearchInput(country="Germany", field="computer", limit=100))
    assert single.total_matches > 0
    assert all(p.university.country == "DE" and "computer" in ((p.field or "") + " " + p.name).lower()
               for p in single.programs)
    literal = search_programs(ProgramSearchInput(country="Germany", field="%", limit=100))
    assert all("%" in ((p.field or "") + " " + p.name) for p in literal.programs)


def test_search_unknown_tuition_and_deadline_flags(tx_conn):
    strict = search_programs(ProgramSearchInput(max_tuition=100000, tuition_currency="EUR", limit=100))
    loose = search_programs(ProgramSearchInput(max_tuition=100000, tuition_currency="EUR", include_unknown_tuition=True, limit=100))
    assert loose.total_matches > strict.total_matches
    assert any(p.tuition_amount is None for p in loose.programs)
    r = search_programs(ProgramSearchInput(deadline_after="2027-01-01", deadline_before="2027-03-31", limit=100))
    assert all(p.application_deadline and "2027-01-01" <= p.application_deadline.isoformat() <= "2027-03-31" for p in r.programs)


def test_search_validation_and_unsupported():
    with pytest.raises(ValidationError):
        ProgramSearchInput(max_tuition=1000)  # currency required
    with pytest.raises(ValidationError):
        ProgramSearchInput(deadline_after="2027-05-01", deadline_before="2027-01-01")
    with pytest.raises(ValidationError):
        ProgramSearchInput(unknown_filter=1)
    with pytest.raises(UnsupportedFilter):
        search_programs(ProgramSearchInput(study_mode="part-time"))
    with pytest.raises(InvalidInput):
        search_programs(ProgramSearchInput(country="Atlantis"))


def test_search_sql_injection_is_inert(tx_conn):
    r = search_programs(ProgramSearchInput(university="x'; DROP TABLE programs; --"))
    assert r.total_matches == 0
    assert tx_conn.execute("SELECT count(*) AS n FROM programs").fetchone()["n"] > 0


def test_database_connection_failure(monkeypatch):
    db.set_connection_factory(None)
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody:pw@127.0.0.1:1/none")
    monkeypatch.setenv("DB_CONNECT_TIMEOUT_SECONDS", "2")
    with pytest.raises(DatabaseUnavailable) as e:
        search_programs(ProgramSearchInput())
    assert "pw@" not in str(e.value.to_dict())
    monkeypatch.setenv("DATABASE_URL", "")
    with pytest.raises(DatabaseUnavailable, match="not set"):
        search_programs(ProgramSearchInput())


# ------------------------------------------------------------------ profile_extraction
def test_extract_only_partial_profile_no_db():
    r = extract_profile(StudentProfileInput(name="  Mona   Adel ", gpa="3,6", gpa_scale=4, ielts_score=7.5,
                                            preferred_countries=["germany", "USA", "germany"], desired_degree="MSc"))
    assert r.action == "extracted_only" and r.student_id is None
    assert r.profile["name"] == "Mona Adel" and r.profile["gpa"] == 3.6
    assert r.profile["preferred_countries"] == ["DE", "US"] and r.profile["desired_degree"] == "Master"
    assert "email" in r.missing_fields and not r.invalid_fields


def test_extract_reports_invalid_fields_individually():
    r = extract_profile(StudentProfileInput(email="not-an-email", gpa=5, gpa_scale=4, toefl_score=150, ielts_score=6.3,
                                            graduation_year=1800, english_level="fluent", name="Ok Name"))
    bad = {i.field for i in r.invalid_fields}
    assert bad == {"email", "gpa", "toefl_score", "ielts_score", "graduation_year", "english_level"}
    assert r.profile == {"name": "Ok Name", "gpa_scale": 4.0}


def test_profile_create_update_preserves_omitted_fields(tx_conn):
    created = extract_profile(StudentProfileInput(save=True, name="Omar Test", email="omar.test@example.test",
                                                  gpa=3.1, gpa_scale=4, nationality="Egypt"))
    sid = created.student_id
    assert created.action == "created" and created.stored_profile["nationality"] == "EG"
    upd = extract_profile(StudentProfileInput(save=True, student_id=sid, ielts_score=7, gpa=None))
    assert upd.action == "updated"
    assert upd.stored_profile["gpa"] == 3.1            # omitted / None => preserved
    assert upd.stored_profile["ielts_score"] == 7.0
    cleared = extract_profile(StudentProfileInput(save=True, student_id=sid, clear_fields=["nationality"]))
    assert cleared.stored_profile["nationality"] is None and cleared.cleared_fields == ["nationality"]


def test_profile_save_rejects_invalid_without_writing(tx_conn, make_student):
    sid = make_student(gpa=Decimal("3.0"), gpa_scale=Decimal("4"))
    r = extract_profile(StudentProfileInput(save=True, student_id=sid, gpa=4.5, bachelor_field="CS"))
    assert r.action == "not_saved_invalid_fields"
    row = tx_conn.execute("SELECT gpa, bachelor_field FROM students WHERE student_id = %s", (sid,)).fetchone()
    assert row["gpa"] == Decimal("3.0") and row["bachelor_field"] is None   # gpa checked against STORED scale


def test_profile_errors(tx_conn, make_student):
    with pytest.raises(NotFound):
        extract_profile(StudentProfileInput(save=True, student_id=999_999_999, name="x"))
    with pytest.raises(InvalidInput):
        extract_profile(StudentProfileInput(save=True, name="No Email"))
    sid = make_student(email="dup@example.test")
    with pytest.raises(Conflict):
        extract_profile(StudentProfileInput(save=True, name="Dup", email="dup@example.test"))
    with pytest.raises(ValidationError):
        StudentProfileInput(clear_fields=["email"])
    with pytest.raises(ValidationError):
        StudentProfileInput(gpa=3, clear_fields=["gpa"])
    assert sid


# ------------------------------------------------------------------ eligibility
PROG = {"program_id": 1, "name": "P", "field": None, "university": "U", "country": "DE", "degree_level": "Master", "language": "English",
        "requirements": "Bachelor's degree in computer science.\nIELTS: 6.5 (Academic)\nTOEFL iBT 90\nMinimum GPA of 2.5",
        "tuition_amount": Decimal("1500"), "tuition_currency": "EUR", "application_deadline": None,
        "program_url": None, "source_url": "https://studyqa.com/x"}


def crit(res, name):
    return next(c for c in res.criteria if c.criterion == name)


def test_eligibility_missing_info_is_needs_review_not_ineligible():
    res = _evaluate(PROG, {}, None, [])
    assert res.overall == "needs_review"
    assert not any(c.status == "not_met" for c in res.criteria)
    assert {"bachelor_degree", "bachelor_field", "gpa", "ielts_score or toefl_score"} <= set(res.missing_information)


def test_eligibility_language_scores_met_and_not_met():
    s = {"bachelor_degree": "BSc Computer Science", "bachelor_field": "computer science", "ielts_score": Decimal("6.0"),
         "gpa": Decimal("3.5"), "gpa_scale": Decimal("4"), "graduation_year": 2024}
    res = _evaluate(PROG, s, None, [])
    assert crit(res, "english_language").status == "not_met" and res.overall == "not_eligible"
    s["ielts_score"] = Decimal("7.0")
    res = _evaluate(PROG, s, None, [])
    assert crit(res, "english_language").status == "met"
    assert crit(res, "gpa").status == "needs_review"          # free-text grade rule is never auto-judged
    assert crit(res, "academic_background").status == "met"
    assert res.overall == "needs_review"
    assert crit(res, "budget").affects_eligibility is False


def test_eligibility_unstructured_requirements():
    prog = {**PROG, "requirements": "Applicants need a strong background and good English skills."}
    s = {"bachelor_degree": "BSc Biology", "bachelor_field": "Biology", "toefl_score": 100}
    res = _evaluate(prog, s, None, [])
    assert crit(res, "english_language").status == "needs_review"   # no minimum stated
    assert crit(res, "academic_background").status == "needs_review"
    assert res.overall == "needs_review"


def test_eligibility_db_paths(tx_conn, make_student, program_ids):
    sid = make_student(bachelor_degree="BSc CS", bachelor_field="Computer Science")
    res = check_eligibility(EligibilityInput(program_id=program_ids[0], student_id=sid))
    assert res.student_id == sid and res.overall in {"eligible", "needs_review", "not_eligible"}
    res = check_eligibility(EligibilityInput(program_id=program_ids[0], profile={"bachelor_field": "Physics", "ielts_score": 3.3}))
    assert any("ielts_score" in c for c in res.caveats)
    with pytest.raises(NotFound):
        check_eligibility(EligibilityInput(program_id=999_999_999, student_id=sid))
    with pytest.raises(NotFound):
        check_eligibility(EligibilityInput(program_id=program_ids[0], student_id=999_999_999))
    with pytest.raises(InvalidInput):
        check_eligibility(EligibilityInput(program_id=program_ids[0], profile={"shoe_size": 42}))
    with pytest.raises(ValidationError):
        EligibilityInput(program_id=1, student_id=1, profile={})


# ------------------------------------------------------------------ program_comparison
def test_comparison_without_preferences_has_no_ranking(tx_conn, program_ids):
    r = compare_programs(ComparisonInput(program_ids=program_ids[:3]))
    assert r.ranking is None and r.ranking_criteria == []
    assert all(c.score is None for c in r.programs)
    for c in r.programs:   # every unavailable item is also surfaced as a disadvantage, never filled in
        assert all(any(k.replace("_", " ") in d for d in c.disadvantages) for k in c.unavailable_data)


def test_comparison_ranking_is_explained(tx_conn):
    tx_conn.execute("DELETE FROM program_reviews")   # compare two old values of programs without a review
    usd = tx_conn.execute("""SELECT program_id FROM programs WHERE tuition_currency = 'USD' AND tuition_amount IS NOT NULL
                             ORDER BY tuition_amount LIMIT 2""").fetchall()
    ids = [r["program_id"] for r in usd]
    r = compare_programs(ComparisonInput(program_ids=ids, preferences={"prefer_lower_tuition": True}))
    assert r.ranking[0] == ids[0]
    best = next(c for c in r.programs if c.program_id == ids[0])
    assert best.score == 1.0 and best.score_breakdown and "tuition" in best.score_breakdown[0]
    assert any("Lowest tuition" in a for a in best.advantages)


def test_comparison_errors(tx_conn, program_ids):
    with pytest.raises(NotFound):
        compare_programs(ComparisonInput(program_ids=[program_ids[0], 999_999_999]))
    with pytest.raises(ValidationError):
        ComparisonInput(program_ids=[1, 1])
    with pytest.raises(ValidationError):
        ComparisonInput(program_ids=[1, 2], preferences={"weights": {"vibes": 1}})
    with pytest.raises(InvalidInput):
        compare_programs(ComparisonInput(program_ids=program_ids[:2], preferences={"max_tuition": 5000}))
