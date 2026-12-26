"""The output guard blocks invented facts and keeps supported ones."""
import pytest

from ai_agent.grounding import check

DATA = [{"name": "P", "tuition_amount": 6800.0, "tuition_currency": "EUR", "application_deadline": "2027-01-15",
         "url": "https://www.tum.de/en/program", "dates": {"year": None, "month": 5, "day": 31}, "ielts": 6.5}]


def run(text, spoken=(), used_tools=True):
    return check(text, evidence=DATA, spoken=list(spoken), used_tools=used_tools)


@pytest.mark.parametrize("text", [
    "I recommend program P: tuition is EUR 6,800 and the deadline is 15 January 2027.",
    "Deadline 2027-01-15, or May 31 for the other intake.",
    "Source: https://www.tum.de/en/program.",
    "الرسوم ٦٨٠٠ يورو",
    "I picked 3 options for you.",
    "Admission is not guaranteed.",
    "I can't say your admission is guaranteed.",
])
def test_supported(text):
    assert run(text).ok, run(text)


@pytest.mark.parametrize("text", [
    "Tuition is 9999 GBP.", "It covers 40% of tuition.", "The deadline is 2099-01-01.", "Apply by March 3.",
    "Deadline: 15 January 2028.", "See https://evil.example/apply", "Program 4711 is best.",
    "الرسوم ٩٩٩٩ يورو",
])
def test_invented_facts_blocked(text):
    assert run(text).unsupported


@pytest.mark.parametrize("text", ["You will definitely be admitted.", "Your admission is guaranteed!", "قبولك مضمون"])
def test_promises_blocked(text):
    assert run(text).promises


def test_students_own_numbers_are_allowed():
    assert run("Your 15000 USD budget is saved.", ["My budget is 15,000 USD"]).ok


def test_amounts_checked_even_without_tools():
    assert run("TUM costs 5000 EUR.", used_tools=False).unsupported
    assert run("Most degrees need 180 ECTS.", used_tools=False).ok


def test_lookalike_characters_do_not_hide_a_claim_or_break_a_true_one():
    evidence = [{"deadline": "2027-01-15"}]
    assert check("The deadline is 2027\u201101\u201115.", evidence=evidence, spoken=[], used_tools=True).ok
    assert check("The deadline is 2027\u201102\u201120.", evidence=evidence, spoken=[], used_tools=True).unsupported == ["2027-02-20"]
    assert not check("You will be admitted.", evidence=[], spoken=[], used_tools=False).ok
    assert check("I can\u2019t say you will be admitted.", evidence=[], spoken=[], used_tools=False).ok
