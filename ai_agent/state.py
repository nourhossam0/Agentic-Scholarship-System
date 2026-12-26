"""LangGraph state for one StudyQA conversation thread (thread_id = conversation_id)."""
from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class StudentState(TypedDict, total=False):
    # identity: set by the backend from the validated session on EVERY turn, never by the model
    user_id: int
    student_id: int
    conversation_id: str
    # conversation (persisted by the checkpointer; this is the conversation_history)
    messages: Annotated[list[AnyMessage], add_messages]
    # loaded fresh from PostgreSQL at the start of each turn (the database is the source of truth)
    profile: dict[str, Any]
    preferences: dict[str, Any]
    recent_searches: list[dict]
    missing_required_fields: list[str]
    # per-turn working data
    current_goal: str | None
    extracted_information: dict[str, Any]
    tool_results: list[dict]
    tool_events: list[dict]
    tool_rounds: int
    final_response: str | None
    error: dict | None
    request_deadline: float
    fault: dict | None
    purpose: str | None   # "manual" (a person) or "test"; decides which share of the free limit may be used
    usage: dict | None    # requests, tokens and waiting time of this turn
    autonomy: str | None
    removed_answers: int
    corrected: bool   # the model already got its one chance to correct an answer in this turn
    escalation: dict | None
    search_plan: dict | None
    last_search: dict | None
    seen_programs: list[dict]   # {id, name} of the last search or comparison: "the Augsburg one" must not become an invented number
    focus: dict | None          # {id, name, university} of the one program under discussion
    # several agents only: the specialists still to work on this turn, first one active, and what the last one passed on
    specialists: list[str]
    handover: str | None
