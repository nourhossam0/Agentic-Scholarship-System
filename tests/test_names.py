"""Program names with their university instead of numbers."""
import pytest

from ai_agent import intent, names

CATALOGUE = [(4, "Informatics (Computer Science)", "Technical University of Munich"), (70, "Computer Science", "University of Freiburg"),
             (49, "Computer Science", "University of Oxford"), (7, "Data Science", "Example University"), (8, "Data Science", "Example University")]


@pytest.mark.parametrize("text, tool, arguments", [
    ("What documents am I missing for Informatics at TUM?", "application_readiness", {"program_ids": [4]}),
    ("What documents am I missing for the Informatics master's at the Technical University of Munich?", "application_readiness", {"program_ids": [4]}),
    ("Compare Informatics at TUM and Computer Science at Freiburg", "program_comparison", {"program_ids": [4, 70]}),
    ("Tell me about Computer Science at the University of Oxford", "get_program_details", {"program_ids": [49]}),
])
def test_names_follow_the_same_path_as_numbers(text, tool, arguments):
    plan = intent.direct_plan(names.replace_names(text, CATALOGUE))
    assert (plan["tool"], plan["arguments"]) == (tool, arguments)


@pytest.mark.parametrize("text", [
    "Tell me about Data Science at Example University",   # fits two programs: do not guess
    "Tell me about Computer Science at Hogwarts", "Find computer science programs in Freiburg", "I studied in Oxford",
])
def test_unclear_names_are_left_to_the_model(text):
    assert names.replace_names(text, CATALOGUE) is None


def test_without_a_catalogue_nothing_breaks(monkeypatch):
    def broken():
        raise OSError("no database")
    monkeypatch.setattr(names, "catalogue", broken)
    assert names.with_numbers("Tell me about Computer Science at Oxford") is None


# A real test conversation of 26 December 2026: "this program" became the invented number 12345, and "most programs expect 3.0" was invented.
SEEN = [{"id": 1, "name": "Automotive Software Engineering"}, {"id": 6, "name": "Software Engineering"}]


def plan(text, seen=SEEN, focus=SEEN[0], monkeypatch=None):
    named = names.with_numbers(text, seen, focus)
    return (intent.direct_plan(named) or intent.program_plan(named)) if named else intent.program_plan(text, (focus or {}).get("id"))


@pytest.mark.parametrize("text, tool", [
    ("is Automotive Software Engineering\nChemnitz University of Technology · Germany match my GPA?", "eligibility"),
    ("does this program accept my gpa", "eligibility"),
    ("what is the missing requirement you need to decide if i match or not", "application_readiness"),
    ("i need to apply for this program", "application_readiness"),
    ("Automotive Software Engineering", "get_program_details"),
])
def test_the_program_under_discussion_is_remembered(monkeypatch, text, tool):
    monkeypatch.setattr(names, "catalogue", lambda: [(1, "Automotive Software Engineering", "Chemnitz University of Technology")])
    found = plan(text)
    assert found["tool"] == tool and 1 in (found["arguments"].get("program_ids") or [found["arguments"].get("program_id")])


@pytest.mark.parametrize("text", ["i want master in software Engineering", "find software engineering programs", "I studied software engineering", "Am I eligible for this program with a lower IELTS?",
                                  "Would I qualify for this program if my IELTS was better?", "Is this program better than the Augsburg one?"])
def test_other_requests_are_not_captured(monkeypatch, text):
    monkeypatch.setattr(names, "catalogue", lambda: [])
    assert plan(text) is None


def test_nothing_is_guessed_without_a_program(monkeypatch):
    monkeypatch.setattr(names, "catalogue", lambda: [])
    assert plan("i need to apply for this program", [], None) is None


def test_invented_scores_and_usual_thresholds_are_removed():
    from ai_agent import grounding
    evidence = [{"program_id": 3, "requirement": "IELTS 5.5 overall", "gpa": 2.64, "gpa_scale": 4.0}]
    bad = lambda reply: grounding.check(reply, evidence=evidence, spoken=[], used_tools=True).unsupported  # noqa: E731
    assert bad("Most such programs expect a GPA of 3.0 or higher.") and bad("You need an IELTS of 6.5.")
    assert bad("Your GPA is below typical thresholds for competitive programs.")
    assert not bad("IELTS 5.5 is needed. Your GPA is 2.64 on a 4.0 scale.") and not bad("The page states no minimum GPA.")


# A second real conversation: after an application and a CV, "what is the deadline of this program" was answered with "which program?".
GOETTINGEN = {"id": 10, "name": "Applied Computer Science"}


def facts(text, focus=GOETTINGEN):
    named = names.with_numbers(text, [], focus)
    found = intent.fact_plan(named or text, None if named else (focus or {}).get("id"))
    return found and (found["arguments"]["program_ids"], found["facts"])


@pytest.mark.parametrize("text, asked", [
    ("what is the deadline of this program", ["deadline"]), ("what is the deadline?", ["deadline"]), ("How much does it cost?", ["tuition"]),
    ("when does this program close?", ["deadline"]), ("what is the tuition and the deadline for it?", ["deadline", "tuition"]),
    ("i would like to apply to this program Applied Computer Science University of Göttingen · Germany , what is the requires English level for it ?", ["language"]),
])
def test_facts_of_the_program_under_discussion(monkeypatch, text, asked):
    monkeypatch.setattr(names, "catalogue", lambda: [(10, "Applied Computer Science", "University of Göttingen")])
    assert facts(text) == ([10], asked)


@pytest.mark.parametrize("text", ["what is the deadline for the Chevening scholarship", "which programs have the lowest tuition", "how long does a visa take",
                                  "Which deadlines are coming up for my applications?", "is there another program with a lower fee than this program"])
def test_other_fact_questions_are_not_captured(monkeypatch, text):
    monkeypatch.setattr(names, "catalogue", lambda: [])
    assert facts(text) is None


def test_no_fact_without_a_program(monkeypatch):
    monkeypatch.setattr(names, "catalogue", lambda: [])
    assert facts("what is the deadline?", None) is None


def test_i_want_is_a_search():
    assert intent.search_plan("I want a Master's in Computer Science in Germany", None)["arguments"] == {
        "country": "DE", "field": "computer science", "degree_level": intent.normalize_degree_level("master"), "limit": 10}
