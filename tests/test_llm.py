"""Direct tests of the Ollama model used by the agent (no mocks). Skipped if Ollama/model is absent."""
from __future__ import annotations

import asyncio
import re
import selectors

import pytest
from langchain_core.messages import HumanMessage, SystemMessage

from ai_agent import llm as llm_mod
from ai_agent.config import AgentSettings
from ai_agent.mcp_adapter import MCPToolbox
from ai_agent.tool_validation import validate_arguments

pytestmark = pytest.mark.llm
S = AgentSettings()
ARABIC = re.compile(r"[\u0600-\u06FF]")


def run(coro):
    return asyncio.run(coro, loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()))


@pytest.fixture(scope="module", autouse=True)
def model_ready():
    h = run(llm_mod.health(S))
    if not h["model"]:
        pytest.skip(h.get("message") or "model not available")


@pytest.mark.parametrize("text,arabic", [
    ("In one sentence, what is a Master's degree?", False),
    ("ما هي درجة الماجستير؟ أجب في جملة واحدة.", True),
    ("يعني إيه ماجستير؟ قولّي في جملة واحدة", True),
    ("Explain باختصار what is IELTS في جملة واحدة", None),
])
def test_answers_in_student_language(text, arabic):
    out = run(llm_mod.build_llm(S).ainvoke([HumanMessage(text)]))
    content = llm_mod.clean(out.content)
    assert content.strip() and "<think>" not in content
    if arabic is True:
        assert ARABIC.search(content)
    elif arabic is False:
        assert not ARABIC.search(content)


@pytest.fixture(scope="module")
def tools():
    async def go():
        tb = MCPToolbox(S)
        await tb.connect()
        try:
            return tb.langchain_tools(), {n: t.input_schema for n, t in tb.tools.items()}
        finally:
            await tb.close()
    return run(go())


@pytest.mark.parametrize("text,expected", [
    ("Find Master's programs in Computer Science in Germany", "program_search"),
    ("عايز ماجستير ذكاء اصطناعي في بريطانيا", "program_search"),
    ("Compare programs 3 and 5", "program_comparison"),
    ("Show me the details of program 12", "get_program_details"),
])
def test_produces_valid_tool_calls(tools, text, expected):
    lc_tools, schemas = tools
    model = llm_mod.build_llm(S).bind_tools(lc_tools)
    sys = SystemMessage("You are a university admission assistant. Use the tools to answer; never invent data.")
    out = run(model.ainvoke([sys, HumanMessage(text)]))
    assert out.tool_calls, f"no tool call; content={out.content[:200]}"
    call = out.tool_calls[0]
    assert call["name"] == expected
    v = validate_arguments(call["args"], schemas[call["name"]])
    assert v.ok, v.errors


def test_no_tool_for_greeting(tools):
    lc_tools, _ = tools
    out = run(llm_mod.build_llm(S).bind_tools(lc_tools).ainvoke(
        [SystemMessage("You are a university admission assistant. Use tools only when needed."), HumanMessage("Hi, thanks!")]))
    assert not out.tool_calls and out.content.strip()
