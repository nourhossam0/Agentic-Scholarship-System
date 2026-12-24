"""Official costs: data integrity, applicant groups, search, comparison and scholarships per program."""
from __future__ import annotations

import re

import pytest

from conftest import requires_db
from mcp_server.costs import groups_for, tuition_text, yearly
from mcp_server.tools.eligibility import EligibilityInput, check_eligibility
from mcp_server.tools.program_comparison import ComparisonInput, compare_programs
from mcp_server.tools.program_details import ProgramDetailsInput, get_program_details
from mcp_server.tools.program_search import ProgramSearchInput, search_programs
from mcp_server.tools.scholarships import ScholarshipMatchInput, for_program, match_scholarships
from scripts import load_new_programs, load_scholarships
from scripts import load_program_costs as loader

COSTS = loader.read()


def cost(group="all", status="fee", amount=None, period=None, currency="EUR"):
    return {"applicant_group": group, "status": status, "amount": amount, "currency": currency if amount else None, "period": period,
            "academic_year": None, "semester_contribution": None, "text": f"{group} {amount}"}


def test_every_cost_has_an_official_source_and_no_gap_is_called_free():
    assert len({(c["program_id"], c["applicant_group"]) for c in COSTS}) == len(COSTS)
    for c in COSTS:
        assert c["source_url"].startswith("https://") and c["checked_on"], c
        if c["status"] == "fee":
            assert c["excerpt"] and c["amount"] and c["currency"] and c["period"]
            assert f"{c['amount']:,.0f}".replace(",", "") in c["excerpt"].replace(",", "").replace(".", ""), c
        elif c["status"] == "no_tuition":
            assert c["excerpt"] and c["amount"] is None
        else:
            assert c["note"] and c["excerpt"] is None and "free" not in c["note"].lower()


@pytest.mark.parametrize("nationality,expected", [("Egypt", {"all", "non_eu_eea", "international"}), ("Italian", {"all", "eu_eea", "international"}),
                                                  ("British", {"all", "non_eu_eea", "home"}), ("Swiss", {"all", "non_eu_eea", "international"})])
def test_groups(nationality, expected):
    assert set(groups_for(nationality)) == expected
    assert len(groups_for(None)) == len(groups_for("Atlantis")) == 5


def test_yearly_fee_uses_the_group_and_never_guesses():
    both = [cost("non_eu_eea", amount=1500, period="semester"), cost("eu_eea", "no_tuition")]
    assert yearly(both, "Egypt") == (3000, "EUR") and yearly(both, "Italy") == (0, "EUR") and yearly(both, None) == (3000, "EUR")
    assert yearly([cost(amount=800, period="credit")], None) is None
    assert yearly([cost(status="not_published")], None) is None
    assert tuition_text({"tuition_amount": None}, both, "Egypt") == "non_eu_eea 1500"


@pytest.fixture
def loaded(tx_conn):
    load_new_programs.load(tx_conn)
    load_scholarships.load(tx_conn)
    if loader.load(tx_conn) != len(COSTS):
        pytest.skip("this catalogue has other program numbers")
    return tx_conn


@requires_db
def test_every_program_has_a_clear_fee_answer(loaded):
    rows = loaded.execute("SELECT p.program_id FROM programs p WHERE p.tuition_amount IS NULL AND NOT EXISTS "
                          "(SELECT 1 FROM program_costs c WHERE c.program_id = p.program_id)").fetchall()
    assert rows == []
    ids = [r["program_id"] for r in loaded.execute("SELECT program_id FROM programs ORDER BY 1")]
    for start in range(0, len(ids), 5):
        for p in get_program_details(ProgramDetailsInput(program_ids=ids[start:start + 5]))["programs"]:
            assert p["tuition_text"] and p["tuition_text"] != "Not recorded yet", p["program_id"]


@requires_db
def test_search_limit_depends_on_nationality(loaded):
    query = {"university": "Stuttgart", "max_tuition": 2000, "tuition_currency": "EUR"}
    assert search_programs(ProgramSearchInput(**query, nationality="Italy")).total_matches == 1
    assert search_programs(ProgramSearchInput(**query, nationality="Egypt")).total_matches == 0
    unknown = search_programs(ProgramSearchInput(**query | {"max_tuition": 3000}))
    assert unknown.total_matches == 1 and any("depend on nationality" in n for n in unknown.notes)


@requires_db
def test_search_reads_the_saved_nationality(loaded, make_student):
    query = {"university": "Stuttgart", "max_tuition": 2000, "tuition_currency": "EUR"}
    assert search_programs(ProgramSearchInput(**query, student_id=make_student(nationality="Italy"))).total_matches == 1
    assert search_programs(ProgramSearchInput(**query, student_id=make_student(nationality="Egypt"))).total_matches == 0


@requires_db
def test_official_cost_replaces_the_old_value_everywhere(loaded):
    p = get_program_details(ProgramDetailsInput(program_ids=[50]))["programs"][0]
    assert p["tuition_amount"] is None and "48,300 GBP per year" in p["tuition_text"]
    table = compare_programs(ComparisonInput(program_ids=[50, 97])).programs
    assert "48,300" in table[0].tuition and "48,300" not in table[1].tuition
    # A reviewed program without an official fee never falls back to the old value.
    assert table[1].tuition.startswith("Not verified") and table[1].tuition_amount is None


@requires_db
def test_budget_check_uses_the_group_of_the_student(loaded):
    def budget(country):
        r = check_eligibility(EligibilityInput(program_id=59, profile={"nationality": country, "max_budget": 1000, "preferred_currency": "EUR"}))
        return next(c.status for c in r.criteria if c.criterion == "budget")
    assert (budget("Egypt"), budget("Italy")) == ("not_met", "met")


@requires_db
def test_scholarships_of_other_universities_are_never_offered(loaded):
    for program in loaded.execute("SELECT program_id, university_id FROM programs").fetchall():
        for s in for_program(loaded, program["program_id"]):
            row = loaded.execute("SELECT scope, university_id FROM scholarships WHERE scholarship_id = %s", (s["scholarship_id"],)).fetchone()
            assert row["scope"] == "general" or row["university_id"] == program["university_id"]


@requires_db
def test_matching_can_be_limited_to_one_program(loaded):
    usable = {s["scholarship_id"] for s in for_program(loaded, 59)}
    result = match_scholarships(ScholarshipMatchInput(profile={"nationality": "Egypt"}, program_id=59, include_closed=True, limit=20))
    assert usable == {m.scholarship_id for m in result.matches} | {m["scholarship_id"] for m in result.not_eligible}


def test_every_new_program_is_complete_and_sourced():
    data = load_new_programs.read()
    costs = {c["program_id"] for c in COSTS}
    for p in data["programs"]:
        assert p["program_url"].startswith("https://") and p["duration_months"] and p["requirements"] and p["program_id"] in costs
        assert all(line in p["requirements"] for line in p["evidence"]["requirements"])
        assert p["application_deadline"] is None and p["deadline_status"] in {"rolling", "not_published"}


@requires_db
def test_new_programs_get_the_scholarships_of_their_university(loaded):
    def names(pid):
        return {s["name"] for s in for_program(loaded, pid)}
    assert "LSE Graduate Support Scheme" in names(124) and "LSE Graduate Support Scheme" not in names(121)
    assert "University of Westminster GREAT Scholarship" in names(121) and "Knight-Hennessy Scholars" in names(110)
    assert "Knight-Hennessy Scholars" not in names(99)
    assert load_new_programs.load(loaded) == 0   # a second run adds nothing


def test_docker_image_contains_every_loader_that_runs_at_start():
    root = loader.ROOT
    started = re.search(r"for loader in \((.*?)\)", (root / "docker" / "entrypoint.py").read_text(encoding="utf-8"))[1]
    for name in re.findall(r'"(\w+)"', started):
        for file in ("Dockerfile", ".dockerignore"):
            assert f"scripts/{name}.py" in (root / file).read_text(encoding="utf-8"), (name, file)
