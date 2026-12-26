"""Everyday wording that must be answered without a language model, and the smaller tool set for unclear requests."""
from __future__ import annotations

import asyncio

import pytest
from langchain_core.messages import AIMessage

from ai_agent.graph import _search_summary
from ai_agent.intent import direct_plan, initial_tools, search_plan
from ai_agent.mcp_adapter import ToolCallResult

from conftest import requires_db
from test_agent_inference import ScriptedModel, call, make_agent, search_data, toolbox, turn  # noqa: F401

FR, DE = {"country": "FR", "limit": 10}, {"country": "DE", "limit": 10}


@pytest.mark.parametrize("text,expected", [
    ("tell me a program in france", FR),
    ("show me a program in Germany", DE),
    ("Give me any programs in Germany please", DE),
    ("do you have programs in the USA?", {"country": "US", "limit": 10}),
    ("Do you have any master's programs in Germany?", DE | {"degree_level": "Master"}),
    ("are there any physics programs in Austria?", {"country": "AT", "field": "physics", "limit": 10}),
    ("Could you please show me some programmes in the UK", {"country": "GB", "limit": 10}),
    ("any master's in robotics in Norway?", {"country": "NO", "field": "robotics", "degree_level": "Master", "limit": 10}),
    ("find all programs in Germany", DE),
    ("tell me about a computer science program in Germany", DE | {"field": "computer science"}),
])
def test_everyday_search_needs_no_model(text, expected):
    plan = search_plan(text, None)
    assert plan and plan["arguments"] == expected and plan["eligibility_count"] is None


@pytest.mark.parametrize("text", [
    "I want a program in Germany", "recommend me a program in Germany", "tell me the best program in Germany", "tell me a joke",
    "give me programs in Germany without tuition", "do you have programs in French?", "are there programs in Germany for me?",
    "tell me about your day", "any country", "give me a program in robotics",
])
def test_open_requests_still_go_to_the_model(text):
    assert direct_plan(text) is None and search_plan(text, None) is None


def test_everyday_wording_for_scholarships_and_one_program():
    assert direct_plan("do you have any scholarships in Germany?") == {
        "tool": "scholarship_search", "arguments": {"study_country": "DE"}, "eligibility_count": None}
    assert direct_plan("tell me about program 12")["arguments"] == {"program_ids": [12]}


def test_uncovered_country_is_answered_without_a_model(toolbox):  # noqa: F811
    data = search_data(count=0) | {"applied_filters": {"country": "FR"}, "covered_countries": ["DE", "GB", "US"]}
    toolbox._call_with_retry.side_effect = None
    toolbox._call_with_retry.return_value = ToolCallResult("program_search", {"country": "FR"}, True, data)
    model = ScriptedModel()
    final = asyncio.run(turn(make_agent(toolbox, model), "tell me a program in france"))
    assert not model.invocations and final["error"] is None
    assert "I only have programs in Germany, the UK and the USA" in final["content"] and "France" in final["content"]


def test_empty_result_in_a_covered_country_does_not_claim_the_country_is_missing():
    text = _search_summary(search_data(count=0) | {"covered_countries": None})
    assert "I only have" not in text and "No programs were returned" in text


def test_unclear_request_gets_few_tools_plus_those_used_before():
    names = {"program_search", "get_program_details", "scholarship_search", "scholarship_match", "save_student_information", "eligibility",
             "create_application", "cancel_application_action", "update_application_status", "read_document", "program_comparison", "recall_memory"}
    small = {"program_search", "get_program_details", "scholarship_search", "scholarship_match", "save_student_information"}
    assert initial_tools("What should I do?", names) == small
    assert "cancel_application_action" in initial_tools("yes, do it", names, {"update_application_status"})
    for text in ("Apply to program 12 for me", "cancel it", "when are my deadlines?", "قدم لي على برنامج 12"):
        assert "create_application" in initial_tools(text, names), text


def test_earlier_tools_stay_available_in_the_conversation(toolbox):  # noqa: F811
    model = ScriptedModel(call("update_application_status", {"application_id": 1, "new_status": "withdrawn"}), AIMessage("Waiting for approval."),
                          AIMessage("Please press Approve."))
    agent = make_agent(toolbox, model)

    async def go():
        await turn(agent, "Withdraw my application")
        await turn(agent, "yes, go on")
    asyncio.run(go())
    assert "update_application_status" in model.invocations[-1][1]


def test_slow_local_model_gets_a_useful_message(toolbox):  # noqa: F811
    local = asyncio.run(turn(make_agent(toolbox, ScriptedModel(asyncio.TimeoutError()), llm_api_key=""), "What should I do?"))
    assert "too slow" in local["content"] and "Find Computer Science programs in Germany" in local["content"]
    hosted = asyncio.run(turn(make_agent(toolbox, ScriptedModel(asyncio.TimeoutError()), llm_api_key="x", llm_model="m"), "What should I do?"))
    assert "too slow" not in hosted["content"]


@requires_db
def test_search_names_the_covered_countries_only_when_the_country_is_missing(tx_conn):
    from mcp_server.tools.program_search import ProgramSearchInput, search_programs
    for country in ("France", "Austria"):
        assert search_programs(ProgramSearchInput(country=country)).covered_countries == ["DE", "GB", "US"]
    assert search_programs(ProgramSearchInput(country="Germany", field="no such subject")).covered_countries is None
    assert search_programs(ProgramSearchInput(country="Germany")).covered_countries is None


@pytest.mark.parametrize("text,ids", [
    ("Compare programs 1, 2 and 3 please", [1, 2, 3]), ("Which is cheaper, program 12 or program 15?", [12, 15]), ("Is program 4 cheaper than 80?", [4, 80]),
    ("What\u2019s the difference between program 4 and 5", [4, 5]), ("\u0642\u0627\u0631\u0646 \u0628\u064a\u0646 \u0627\u0644\u0628\u0631\u0646\u0627\u0645\u062c 7 \u0648 9", [7, 9]),
])
def test_comparison_by_number_needs_no_model(text, ids):
    assert direct_plan(text) == {"tool": "program_comparison", "arguments": {"program_ids": ids}, "eligibility_count": None}


@pytest.mark.parametrize("text", ["Compare them", "Which is better, 4 or 5?", "compare 4 and 4", "compare 4 with programs in the UK", "compare 4 and 5 and check my eligibility"])
def test_comparisons_that_need_judgement_or_more_go_to_the_model(text):
    assert direct_plan(text) is None
