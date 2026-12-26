"""Fast graph regressions using the real adapter validation and scripted inference."""
from __future__ import annotations

import asyncio
from collections import deque
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from mcp.types import ToolAnnotations

from ai_agent.agent import StudyQAAgent
from ai_agent.config import AgentSettings
from ai_agent import local_tools
from ai_agent.graph import _trim_history, build_graph
from ai_agent.intent import initial_tools, simple_search, search_plan, subsequent_tools
from ai_agent.mcp_adapter import MCPToolbox, ToolCallResult
from backend.api.conversations import _cards
from backend.services import student_service
from mcp_server.tools.application_tracking import ConfirmActionInput, UpdateStatusInput
from mcp_server.tools.eligibility import EligibilityInput
from mcp_server.tools.profile_extraction import StudentProfileInput
from mcp_server.tools.program_search import ProgramSearchInput
from mcp_server.normalization import normalize_country


def call(name, args, call_id="call"):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


class ScriptedModel:
    def __init__(self, *replies):
        self.replies = deque(replies)
        self.invocations = []

    def bind_tools(self, tools):
        async def invoke(messages):
            return await self.invoke(messages, {t.name for t in tools})
        return SimpleNamespace(ainvoke=invoke)

    async def ainvoke(self, messages):
        return await self.invoke(messages, set())

    async def invoke(self, messages, names):
        self.invocations.append((messages, names))
        reply = self.replies.popleft()
        if isinstance(reply, Exception):
            raise reply
        return reply


def search_data(country="DE", field=None, count=20, limit=20, **extra_filters):
    filters = {"country": country} | extra_filters
    if field:
        filters["field_contains"] = field
    return {"total_matches": count, "returned": min(count, limit), "offset": 0, "applied_filters": filters,
            "programs": [{"program_id": i, "name": f"{field or 'Computer Science'} {i}",
                          "tuition_amount": 1234.56 if i == 1 else None, "tuition_currency": "EUR" if i == 1 else None,
                          "application_deadline": "2027-06-01" if i == 1 else None,
                          "university": {"name": "University", "country": country}, "program_url": "https://example.org"}
                         for i in range(1, min(count, limit) + 1)]}


@pytest.fixture
def toolbox(monkeypatch):
    tb = MCPToolbox()
    for name, model, read_only in (
        ("program_search", ProgramSearchInput, True),
        ("eligibility", EligibilityInput, True),
        ("profile_extraction", StudentProfileInput, False),
        ("update_application_status", UpdateStatusInput, False),
        ("confirm_application_action", ConfirmActionInput, False),
    ):
        tb.tools[name] = SimpleNamespace(input_schema=model.model_json_schema(), description=f"USE {name}",
                                         annotations=ToolAnnotations(readOnlyHint=read_only))
    monkeypatch.setattr(student_service, "get_profile", lambda _: {"gpa": 3.5, "name": "Student", "email": "private@example.org"})

    async def execute(name, args):
        if name == "program_search":
            country = normalize_country(args.get("country") or "Germany")
            data = search_data(country, args.get("field"), limit=args.get("limit", 20),
                               **{k: args[k] for k in ("degree_level", "language", "max_tuition", "tuition_currency") if k in args})
        elif name == "eligibility":
            data = {"overall": "needs_review", "student_id": args.get("student_id"),
                    "program": {"program_id": args["program_id"], "name": f"Program {args['program_id']}"},
                    "missing_information": ["bachelor_degree"]}
        elif name == "update_application_status":
            data = {"result": "confirmation_required", "action_id": "action", "confirmation_code": "server-secret"}
        else:
            data = {"action": "extracted_only"}
        return ToolCallResult(name, args, True, data=data)

    tb._call_with_retry = AsyncMock(side_effect=execute)
    return tb


def make_agent(toolbox, model, **kwargs):
    agent = StudyQAAgent(AgentSettings(**kwargs))
    agent.toolbox = toolbox
    agent.graph = build_graph(model, toolbox, agent.settings, InMemorySaver())
    return agent


async def turn(agent, text, *, thread="thread", user_id=1, student_id=7):
    events = [e async for e in agent.run_turn(user_id=user_id, student_id=student_id, conversation_id=thread, text=text)]
    assert events[-1]["type"] == "final"
    return events[-1]


def test_simple_search_skips_all_inference_and_keeps_full_results(toolbox):
    model = ScriptedModel()
    agent = make_agent(toolbox, model)
    final = asyncio.run(turn(agent, "Find 20 Computer Science programs in Germany"))
    assert not model.invocations
    assert "Found 20" in final["content"] and final["error"] is None
    assert len(final["tools"][0]["data"]["programs"]) == 20
    assert len(_cards(final["tools"])[0]["programs"]) == 20
    assert final["tools"][0]["arguments"] == {"country": "DE", "field": "computer science", "limit": 20, "student_id": 7}
    assert "1234.56" not in final["content"]  # the card renders this directly
    result = ToolCallResult("program_search", {}, True, search_data()).for_llm()
    assert "remaining_program_ids" in result and "program_url" not in result and "Computer Science 20" not in result


def test_complex_request_continues_with_relevant_tools_and_grounded_results(toolbox):
    model = ScriptedModel(call("program_search", {"country": "Germany"}),
                          call("eligibility", {"program_id": 1, "student_id": 999}, "elig"),
                          AIMessage("Invented tuition 9999 GBP and deadline 2099-01-01."))
    final = asyncio.run(turn(make_agent(toolbox, model), "Find programs in Germany for international students"))
    assert "eligibility" in model.invocations[1][1]
    assert "update_application_status" not in model.invocations[1][1]
    assert [r["name"] for r in final["tools"]] == ["program_search", "eligibility"]
    assert final["tools"][1]["data"]["student_id"] == 7
    assert "needs review" in final["content"] and "9999 GBP" not in final["content"] and "2099" not in final["content"]
    cards = _cards(final["tools"])
    assert cards[0]["programs"][0]["tuition_currency"] == "EUR"
    assert cards[0]["programs"][0]["application_deadline"] == "2027-06-01"


def test_followup_retains_search_filters_and_ids(toolbox):
    model = ScriptedModel()
    agent = make_agent(toolbox, model, history_messages=4)

    async def go():
        await turn(agent, "Find 12 Master's programs in Computer Science in Germany")
        await turn(agent, "Under 5000 EUR")
        await turn(agent, "Only English")
        return await turn(agent, "What about the UK instead?")

    final = asyncio.run(go())
    assert not model.invocations
    assert len(final["tools"]) == 1 and final["tools"][0]["data"]["applied_filters"]["country"] == "GB"
    assert final["tools"][0]["arguments"] == {"country": "GB", "field": "computer science", "degree_level": "Master",
                                             "limit": 12, "max_tuition": 5000.0, "tuition_currency": "EUR",
                                             "language": "en", "offset": 0, "student_id": 7}
    assert _cards(final["tools"])[0]["programs"][0]["tuition_currency"] == "EUR"
    assert "GBP" not in final["content"]


def test_current_turn_history_is_never_dropped():
    messages = [HumanMessage("Find programs")]
    for i in range(5):
        messages.extend([call("program_search", {}, str(i)), ToolMessage("result", tool_call_id=str(i))])
    assert _trim_history(messages, 4) == messages


def test_duplicate_call_reuses_result(toolbox):
    model = ScriptedModel(call("program_search", {"country": "Germany", "limit": "10"}),
                          call("program_search", {"limit": 10, "country": "Germany"}, "duplicate"),
                          AIMessage("Results."))
    final = asyncio.run(turn(make_agent(toolbox, model), "Find programs and tell me what is available"))
    assert toolbox._call_with_retry.await_count == 1 and len(final["tools"]) == 1
    assert any("Repeated call" in str(m.content) for m in model.invocations[-1][0])


def test_read_after_profile_write_uses_fresh_result(toolbox, monkeypatch):
    save = AsyncMock(return_value=(True, {"saved": {"gpa": 3.7}}, None, [], {"gpa": 3.7}))
    monkeypatch.setattr(local_tools, "save_student_information", save)
    model = ScriptedModel(call("eligibility", {"program_id": 1}),
                          call("save_student_information", {"gpa": 3.7}, "save"),
                          call("eligibility", {"program_id": 1}, "after_save"),
                          AIMessage("Updated eligibility needs review."))
    final = asyncio.run(turn(make_agent(toolbox, model), "Check eligibility, save my corrected GPA and check again"))
    assert toolbox._call_with_retry.await_count == 2
    assert save.await_count == 1 and final["extracted"] == {"gpa": 3.7}
    assert len(final["tools"]) == 3


def test_empty_search_is_deterministic_and_suggests_relaxation(toolbox):
    toolbox._call_with_retry.side_effect = None
    toolbox._call_with_retry.return_value = ToolCallResult("program_search", {"country": "Germany"}, True, search_data(count=0))
    model = ScriptedModel()
    final = asyncio.run(turn(make_agent(toolbox, model), "Find programs in Germany"))
    assert not model.invocations and "No programs were returned" in final["content"]


@pytest.mark.parametrize("failure", [asyncio.TimeoutError(), RuntimeError("model failed")])
def test_inference_failure_preserves_successful_results(toolbox, failure):
    model = ScriptedModel(call("program_search", {"country": "Germany"}), failure)
    final = asyncio.run(turn(make_agent(toolbox, model), "Find programs and compare them"))
    assert final["error"]["stage"] == "after_tools"
    assert "incomplete" in final["content"] and "Found 20" in final["content"]
    assert len(_cards(final["tools"])[0]["programs"]) == 20


def test_initial_timeout_does_not_reuse_previous_results(toolbox):
    model = ScriptedModel(asyncio.TimeoutError())
    agent = make_agent(toolbox, model)

    async def go():
        await turn(agent, "Find programs in Germany")
        return await turn(agent, "Compare them")

    final = asyncio.run(go())
    assert final["error"] == {"code": "llm_timeout", "stage": "initial", "slow_model": True}
    assert final["tools"] == []


def test_hidden_tools_and_confirmation_survive_expansion_and_timeout(toolbox):
    model = ScriptedModel(call("update_application_status", {"application_id": 1, "student_id": 999, "new_status": "withdrawn"}),
                          call("confirm_application_action", {"action_id": "action", "confirmation_code": "guess"}, "hidden"),
                          asyncio.TimeoutError())
    final = asyncio.run(turn(make_agent(toolbox, model), "Withdraw my application"))
    assert all("confirm_application_action" not in names and "profile_extraction" not in names for _, names in model.invocations)
    assert final["tools"][1]["error"]["code"] == "unknown_tool"
    assert toolbox._call_with_retry.await_count == 1
    assert toolbox._call_with_retry.await_args.args[1]["student_id"] == 7
    assert "server-secret" not in str(final) and "Press Approve" in final["content"]
    assert toolbox.pending.pop("action", 8) is None
    assert toolbox.pending.pop("action", 7) == "server-secret"
    denied = asyncio.run(toolbox.call("profile_extraction", {"save": True}, 7))
    assert denied.error["code"] == "unknown_tool"
    allowed = asyncio.run(toolbox.call("profile_extraction", {"save": True}, 7, from_model=False))
    assert allowed.ok and toolbox._call_with_retry.await_args.args[1]["save"] is False


def test_disconnected_write_is_not_retried(toolbox):
    client = SimpleNamespace(call_tool=AsyncMock(side_effect=OSError("disconnected")))
    toolbox._client = client
    toolbox.close = AsyncMock()
    toolbox.connect = AsyncMock()
    result = asyncio.run(MCPToolbox._call_with_retry(toolbox, "update_application_status", {"application_id": 1}))
    assert not result.ok and result.error["code"] == "mcp_unavailable"
    assert client.call_tool.await_count == 1 and toolbox.connect.await_count == 0


def test_ambiguous_and_multilingual_selection(toolbox):
    names = set(toolbox.exposed_tools())
    assert initial_tools("Can I get into program 12?", names) >= {"eligibility", "program_search"}
    assert initial_tools("What about the UK instead?", names) == {"program_search", "save_student_information"} & names
    assert simple_search("Find Master's programs in Computer Science in the UK") == {
        "country": "GB", "field_contains": "computer science", "degree_level": "Master"}
    assert simple_search("Find Computer Science programs") == {"field_contains": "computer science"}
    assert simple_search("Find programs") == {}
    assert simple_search("Find programs in Germany and check eligibility") is None


def test_explicit_search_and_eligibility_uses_authenticated_bounded_checks(toolbox):
    model = ScriptedModel()
    final = asyncio.run(turn(make_agent(toolbox, model),
        "Find 10 Master's programs in Computer Science in Germany and check whether I'm eligible for the first 3"))
    assert not model.invocations
    assert [r["name"] for r in final["tools"]] == ["program_search", "eligibility", "eligibility", "eligibility"]
    assert [r["arguments"]["program_id"] for r in final["tools"][1:]] == [1, 2, 3]
    assert all(r["arguments"]["student_id"] == 7 for r in final["tools"][1:])
    assert "3 of 10 returned programs" in final["content"] and "bachelor_degree" in final["content"]
    assert "unchecked" not in final["content"] or "unknown" in final["content"]


def test_eligibility_batch_cap_reports_unchecked_programs(toolbox):
    model = ScriptedModel()
    final = asyncio.run(turn(make_agent(toolbox, model),
        "Find 10 programs in Germany and check my eligibility for all of them"))
    assert not model.invocations
    assert len(final["tools"]) == 6
    assert "5 of 10 returned programs" in final["content"]
    assert "incomplete (5 of 10)" in final["content"] and "unknown eligibility" in final["content"]


def test_context_scoped_to_conversation_and_owner(toolbox):
    model = ScriptedModel(AIMessage("Which search should I use?"))
    agent = make_agent(toolbox, model)

    async def go():
        await turn(agent, "Find Computer Science programs in Germany", thread="a")
        separate = await turn(agent, "What about the UK instead?", thread="b")
        denied = await turn(agent, "What about the UK instead?", thread="a", user_id=2, student_id=8)
        return separate, denied

    separate, denied = asyncio.run(go())
    assert separate["tools"] == [] and len(model.invocations) == 1
    assert all("computer science" not in str(m.content).lower() for m in model.invocations[0][0])
    assert denied["error"]["code"] == "authorization_failed" and denied["tools"] == []
    assert toolbox._call_with_retry.await_count == 1


def test_search_context_from_model_search_keeps_unchanged_filters(toolbox):
    model = ScriptedModel(call("program_search", {"countries": ["DE", "US"], "field": "Physics",
                                                 "limit": 4, "offset": 12, "sort_by": "deadline"}),
                          AIMessage("Search complete."))
    agent = make_agent(toolbox, model)

    async def go():
        await turn(agent, "Could you look for something interesting in physics?")
        return await turn(agent, "How about Canada instead?")

    final = asyncio.run(go())
    assert len(model.invocations) == 2
    assert final["tools"][0]["arguments"] == {"country": "CA", "field": "Physics", "limit": 4,
                                             "offset": 0, "sort_by": "deadline", "student_id": 7}


def test_subsequent_tools_contracts_and_ambiguous_fallback(toolbox):
    available = set(toolbox.exposed_tools()) | {"get_program_details", "program_comparison", "save_student_information"}
    assert initial_tools("What should I do?", available) == {"program_search", "get_program_details", "save_student_information"}
    assert subsequent_tools("What should I do?", available, [{"name": "program_search"}]) == {
        "program_search", "get_program_details"}
    assert subsequent_tools("Find programs and compare them", available, [{"name": "program_search"}]) == {
        "program_search", "get_program_details", "program_comparison"}
    assert search_plan("Find programs in Germany and compare them", None) is None
    assert search_plan("What about the UK instead?", None) is None
    assert search_plan("What about the UK instead and compare them", {"country": "DE"}) is None
    assert search_plan("Find a Master's in Physics in Canada", None)["arguments"] == {
        "country": "CA", "field": "physics", "degree_level": "Master", "limit": 10}
    assert search_plan("Find CS Master's programs in Germany", None)["arguments"]["field"] == "computer science"
    assert search_plan("Find public programs in Germany", None) is None
    assert search_plan("Find programs in University College in Germany", None) is None


def test_request_budget_preserves_completed_checks_and_cancels_slow_tool(toolbox):
    original = toolbox._call_with_retry.side_effect
    cancelled = []

    async def execute(name, args):
        if name == "eligibility" and args["program_id"] == 2:
            try:
                await asyncio.sleep(60)
            finally:
                cancelled.append(True)
        return await original(name, args)

    toolbox._call_with_retry.side_effect = execute
    model = ScriptedModel()
    final = asyncio.run(turn(make_agent(toolbox, model, request_timeout_s=0.5),
        "Find 5 programs in Germany and check my eligibility for all of them"))
    assert final["error"]["code"] == "request_timeout"
    assert cancelled == [True]
    assert [r["arguments"].get("program_id") for r in final["tools"] if r["name"] == "eligibility" and r["ok"]] == [1]
    assert "1 of 5 returned programs" in final["content"] and "incomplete" in final["content"]
    assert toolbox._call_with_retry.await_count == 3  # search, first eligibility, timed-out second
    assert len(_cards(final["tools"])[0]["programs"]) == 5


def test_client_cancellation_propagates_to_active_tool(toolbox):
    started, stopped = asyncio.Event(), asyncio.Event()

    async def execute(name, args):
        started.set()
        try:
            await asyncio.sleep(60)
        finally:
            stopped.set()

    toolbox._call_with_retry.side_effect = execute

    async def go():
        task = asyncio.create_task(turn(make_agent(toolbox, ScriptedModel()), "Find programs in Germany"))
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert stopped.is_set()

    asyncio.run(go())


def test_grounded_model_answer_is_kept_after_a_search(toolbox):
    answer = "I recommend Computer Science 1: tuition is EUR 1,234.56 and the deadline is 1 June 2027."
    model = ScriptedModel(call("program_search", {"country": "Germany"}), AIMessage(answer))
    final = asyncio.run(turn(make_agent(toolbox, model), "Find programs in Germany and recommend one"))
    assert final["content"] == answer and final["error"] is None


def test_promise_of_admission_is_replaced(toolbox):
    model = ScriptedModel(AIMessage("Your admission is guaranteed!"))
    final = asyncio.run(turn(make_agent(toolbox, model), "Will I get in?"))
    assert "guaranteed" not in final["content"]


def test_unlisted_mcp_tool_is_hidden_from_the_model(toolbox):
    toolbox.tools["drop_everything"] = toolbox.tools["program_search"]
    assert "drop_everything" not in toolbox.exposed_tools()
    assert asyncio.run(toolbox.call("drop_everything", {}, 7)).error["code"] == "unknown_tool"


@pytest.mark.parametrize("kind,code", [("tool_error", "tool_error"), ("tool_timeout", "tool_timeout"), ("bad_result", "invalid_tool_result")])
def test_injected_tool_fault_fails_gracefully(toolbox, monkeypatch, kind, code):
    monkeypatch.setenv("ENABLE_FAULT_INJECTION", "true")

    async def go():
        events = [e async for e in make_agent(toolbox, ScriptedModel()).run_turn(
            user_id=1, student_id=7, conversation_id="fault", text="Find programs in Germany", fault={"kind": kind, "target": "program_search"})]
        return events[-1]

    final = asyncio.run(go())
    assert final["tools"][0]["error"]["code"] == code
    assert final["error"]["code"] == "tool_error" and final["content"]


def test_faults_are_inert_unless_enabled(toolbox, monkeypatch):
    from ai_agent import faults
    monkeypatch.delenv("ENABLE_FAULT_INJECTION", raising=False)
    assert faults.parse("tool_error:program_search") is None
    assert faults.tool_fault({"kind": "tool_error", "target": "*"}, "program_search") is None
    with pytest.raises(PermissionError):
        faults.set_global("tool_error")


# AGENT_MODE=several: the version that is only used to compare with the single agent.

@pytest.fixture
def several(monkeypatch):
    monkeypatch.setenv("AGENT_MODE", "several")


def test_coordinator_passes_the_question_to_one_specialist_with_only_its_tools(toolbox, several):
    model = ScriptedModel(AIMessage("programs"), call("program_search", {"country": "Germany"}), AIMessage("Please check the results above."))
    final = asyncio.run(turn(make_agent(toolbox, model), "Which programs in Germany would suit international students?"))
    assert len(model.invocations) == 3
    messages, names = model.invocations[1]
    assert {"program_search", "eligibility", local_tools.SAVE_TOOL_NAME} <= names and "update_application_status" not in names
    assert "programs specialist" in messages[0].content and "Never invent facts" in messages[0].content
    assert [r["name"] for r in final["tools"]] == ["program_search"] and final["error"] is None


def test_two_specialists_work_in_order_and_share_the_results(toolbox, several):
    model = ScriptedModel(AIMessage("programs, applications"), call("program_search", {"country": "Germany"}), AIMessage("Search finished."),
                          call("update_application_status", {"application_id": 3, "new_status": "submitted"}, "second"), AIMessage("Please press Approve."))
    final = asyncio.run(turn(make_agent(toolbox, model), "Which programs in Germany suit me, and submit application 3"))
    messages, names = model.invocations[3]
    assert "applications specialist" in messages[0].content and "update_application_status" in names and "program_search" not in names
    assert "Search finished." in messages[-1].content and isinstance(messages[-1], HumanMessage)
    assert any(isinstance(m, ToolMessage) and m.name == "program_search" for m in messages)
    assert [r["name"] for r in final["tools"]] == ["program_search", "update_application_status"]
    assert final["tools"][1]["data"]["result"] == "confirmation_required"   # the approval stays, whoever asks


def test_unclear_choice_and_failing_coordinator_are_handled(toolbox, several):
    model = ScriptedModel(AIMessage("I am not sure"), AIMessage("Which program do you mean?"))
    assert "Which program" in asyncio.run(turn(make_agent(toolbox, model), "Am I eligible?"))["content"]
    assert "programs specialist" in model.invocations[1][0][0].content
    down = ScriptedModel(ConnectionError("connection refused"))
    final = asyncio.run(turn(make_agent(toolbox, down), "Am I eligible?"))
    assert final["error"]["code"] == "llm_unavailable" and len(down.invocations) == 1


def test_several_agents_stay_within_the_shared_step_limit(toolbox, several):
    model = ScriptedModel(AIMessage("programs"), call("program_search", {"country": "Germany"}), call("eligibility", {"program_id": 1}, "b"), AIMessage("Done."))
    asyncio.run(turn(make_agent(toolbox, model, max_tool_rounds=2), "Which programs in Germany suit me?"))
    assert model.invocations[-1][1] == set()


def test_direct_searches_need_no_coordinator_and_the_mode_is_off_by_default(toolbox, monkeypatch):
    from ai_agent import prompts
    assert not prompts.several_agents() and "agents" not in prompts.version()
    monkeypatch.setenv("AGENT_MODE", "several")
    assert prompts.version().endswith("+agents")
    model = ScriptedModel()
    assert "Found 20" in asyncio.run(turn(make_agent(toolbox, model), "Find 20 Computer Science programs in Germany"))["content"]
    assert not model.invocations


AVAILABLE = {"program_search", "get_program_details", "eligibility", "program_comparison", "scholarship_search", "scholarship_match",
             "create_application", "save_student_information", "recall_memory"}


@pytest.mark.parametrize("text,tool", [
    ("Do I satisfy all the conditions of program 12?", "eligibility"), ("Would I still qualify with a lower grade?", "eligibility"),
    ("Is my English good enough for program 9?", "eligibility"), ("What is the difference between programs 3 and 4?", "program_comparison"),
    ("Which one is shorter, 3 or 4?", "program_comparison"), ("Is the first cheaper than the second?", "program_comparison"),
    ("Does the Commonwealth one cover rent?", "scholarship_search"), ("Is Knight-Hennessy still open?", "scholarship_search"),
])
def test_other_wordings_offer_the_right_tool(text, tool):
    offered = initial_tools(text, AVAILABLE)
    assert tool in offered and len(offered) < len(AVAILABLE)


def test_program_numbers_are_read_only_where_a_program_is_meant():
    from ai_agent.intent import named_programs
    assert named_programs("Tell me about programme 12") == [12]
    assert named_programs("programs 3, 4 and #9 please") == [3, 4, 9]
    assert named_programs("Between 21 and 22, which one is shorter?") == [21, 22]
    for text in ("a budget between 5000 and 9000 euros, which one is cheaper?", "between 12 and 24 months", "I graduated in 2023",
                 "Find 20 programs in Germany", "IELTS between 6 and 7"):
        assert named_programs(text) == [], text


def details_tool(toolbox):
    from mcp_server.tools.program_details import ProgramDetailsInput
    toolbox.tools["get_program_details"] = SimpleNamespace(input_schema=ProgramDetailsInput.model_json_schema(), description="USE",
                                                           annotations=ToolAnnotations(readOnlyHint=True))
    toolbox._call_with_retry = AsyncMock(side_effect=lambda name, args: ToolCallResult(name, args, True, data={"programs": [], "not_found": args["program_ids"]}))


def test_named_program_is_looked_up_when_the_model_answers_without_looking(toolbox):
    details_tool(toolbox)
    model = ScriptedModel(AIMessage("There is no such program."), AIMessage("Program 4711 was not found."))
    final = asyncio.run(turn(make_agent(toolbox, model), "How big is program 4711?"))
    assert [(r["name"], r["arguments"]["program_ids"]) for r in final["tools"]] == [("get_program_details", [4711])]
    assert final["content"] == "Program 4711 was not found." and len(model.invocations) == 2


def test_unsupported_answer_gets_one_chance_to_be_corrected(toolbox):
    good = "Computer Science 1 costs EUR 1,234.56."
    model = ScriptedModel(call("program_search", {"country": "Germany"}), AIMessage("It costs 9999 EUR."), AIMessage(good))
    final = asyncio.run(turn(make_agent(toolbox, model), "Find programs in Germany and recommend one"))
    assert final["content"] == good
    assert "9999" in model.invocations[2][0][-1].content and "9999" not in final["content"]
    model = ScriptedModel(AIMessage("It costs 9999 EUR."), AIMessage("It costs 8888 EUR."))   # never a third attempt
    final = asyncio.run(turn(make_agent(toolbox, model), "What does it cost?", thread="other"))
    assert len(model.invocations) == 2 and "8888" not in final["content"] and "9999" not in final["content"]


def test_failed_correction_keeps_the_honest_message(toolbox):
    model = ScriptedModel(AIMessage("It costs 9999 EUR."), ConnectionError("refused"))
    final = asyncio.run(turn(make_agent(toolbox, model), "What does it cost?"))
    assert final["error"] is None and "9999" not in final["content"] and "removed" in final["content"]


def test_nationality_is_saved_only_when_the_student_said_it():
    drop = local_tools.drop_unstated
    assert drop({"nationality": "Egypt", "bachelor_degree": "unknown", "graduation_year": 2021}, ["I finished at Alexandria University in 2021"]) \
        == ({"graduation_year": 2021}, ["bachelor_degree", "nationality"])
    for said in ("I am Egyptian", "we Egyptians", "I hold a passport from Egypt", "\u0623\u0646\u0627 \u0645\u0635\u0631\u064a"):
        assert drop({"nationality": "Egypt"}, [said])[1] == [], said
    assert drop({"nationality": "India"}, ["I studied in Cairo"])[1] == ["nationality"]


def test_assumed_score_keeps_the_rest_of_the_saved_profile(toolbox, monkeypatch):
    monkeypatch.setattr(student_service, "get_profile", lambda _: {"gpa": 3.5, "bachelor_field": "Physics", "ielts_score": 7, "name": "Student", "email": "private@example.org"})
    model = ScriptedModel(call("eligibility", {"program_id": 1, "profile": {"ielts_score": 5}}), AIMessage("Needs review."))
    final = asyncio.run(turn(make_agent(toolbox, model), "Am I eligible for program 1 with a lower IELTS?"))
    assert final["tools"][0]["arguments"] == {"program_id": 1, "profile": {"gpa": 3.5, "bachelor_field": "Physics", "ielts_score": 5}}


def test_seed_is_fixed_unless_independent_runs_are_asked_for(monkeypatch):
    monkeypatch.delenv("OLLAMA_SEED", raising=False)
    assert AgentSettings().seed == 7
    monkeypatch.setenv("OLLAMA_SEED", "random")
    assert AgentSettings().seed is None
