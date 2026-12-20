"""Argument validation against the real MCP schemas (no database needed)."""
from __future__ import annotations

import asyncio

import pytest
from mcp import Client

from ai_agent.tool_validation import llm_view, validate_arguments
from mcp_server.server import mcp


@pytest.fixture(scope="module")
def schemas():
    async def go():
        async with Client(mcp) as c:
            return {t.name: t.input_schema for t in (await c.list_tools()).tools}
    return asyncio.run(go())


def test_correct_types_pass_unchanged(schemas):
    args = {"field": "Computer Science", "include_unknown_tuition": True, "include_unknown_deadline": False, "limit": 20, "offset": 0}
    out = validate_arguments(args, schemas["program_search"])
    assert out.ok and not out.repairs and out.arguments == args


def test_string_types_are_repaired_and_reported(schemas):
    out = validate_arguments({"include_unknown_tuition": "True", "include_unknown_deadline": "false", "limit": "20",
                              "offset": "0", "max_tuition": "3000", "tuition_currency": "EUR"}, schemas["program_search"])
    assert out.ok
    assert out.arguments == {"include_unknown_tuition": True, "include_unknown_deadline": False, "limit": 20, "offset": 0,
                             "max_tuition": 3000, "tuition_currency": "EUR"}
    assert isinstance(out.arguments["include_unknown_tuition"], bool) and isinstance(out.arguments["limit"], int)
    assert len(out.repairs) == 5


def test_nulls_are_omitted_not_stringified(schemas):
    out = validate_arguments({"country": None, "university": "null", "field": "AI"}, schemas["program_search"])
    assert out.ok and out.arguments == {"field": "AI"}


def test_errors_for_unfixable_values(schemas):
    out = validate_arguments({"limit": "twenty", "include_unknown_tuition": "maybe", "colour": "red", "sort_by": "price"},
                             schemas["program_search"])
    assert not out.ok
    text = " ".join(out.errors)
    assert "limit" in text and "include_unknown_tuition" in text and "colour: unknown argument" in text and "sort_by" in text


def test_required_and_nested(schemas):
    assert "program_ids: required argument is missing" in validate_arguments({}, schemas["program_comparison"]).errors
    out = validate_arguments({"program_ids": ["1", 2], "preferences": {"prefer_lower_tuition": "true"}}, schemas["program_comparison"])
    assert out.ok and out.arguments == {"program_ids": [1, 2], "preferences": {"prefer_lower_tuition": True}}
    out = validate_arguments({"program_ids": [1, 2], "preferences": {"cheapest": True}}, schemas["program_comparison"])
    assert any("preferences.cheapest" in e for e in out.errors)
    out = validate_arguments({"countries": "Germany"}, schemas["program_search"])
    assert out.ok and out.arguments == {"countries": ["Germany"]}


def test_llm_view_is_flat_and_keeps_information(schemas):
    v = llm_view(schemas["program_search"])
    assert v["properties"]["limit"]["type"] == "integer" and ">= 1" in v["properties"]["limit"]["description"]
    assert v["properties"]["include_unknown_tuition"]["type"] == "boolean"
    assert v["properties"]["sort_by"]["enum"] == ["name", "tuition", "deadline", "university"]
    assert all("anyOf" not in p and "$ref" not in p for p in v["properties"].values())
    hidden = llm_view(schemas["eligibility"], {"student_id"})
    assert "student_id" not in hidden["properties"] and hidden["required"] == ["program_id"]
    cmp = llm_view(schemas["program_comparison"], {"student_id"})
    assert cmp["properties"]["preferences"]["type"] == "object" and "prefer_lower_tuition" in cmp["properties"]["preferences"]["description"]
