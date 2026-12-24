"""Conversations and the streaming chat endpoint."""
from __future__ import annotations

import asyncio
import json
import logging

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ai_agent import faults, telemetry

from ..services import conversation_service as conv
from ..services import memory_service as memory
from ..services import oversight_service as oversight
from .deps import agent_of, current_user

router = APIRouter(prefix="/api/conversations", tags=["conversations"])
log = logging.getLogger("studyqa.chat")


WRITES = {"save_student_information", "create_application", "manage_application_documents", "cancel_application_action"}


class NewConversation(BaseModel):
    title: str | None = Field(None, max_length=120)


class Rename(BaseModel):
    title: str = Field(..., max_length=120)


class ChatIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)


@router.get("")
async def list_conversations(user=Depends(current_user)):
    return {"conversations": await asyncio.to_thread(conv.list_for_user, user.user_id)}


@router.post("", status_code=201)
async def create_conversation(body: NewConversation, user=Depends(current_user)):
    return await asyncio.to_thread(conv.create, user.user_id, body.title)


@router.get("/{conversation_id}")
async def get_conversation(conversation_id: str, user=Depends(current_user)):
    c = await asyncio.to_thread(conv.get, user.user_id, conversation_id)
    return c | {"messages": await asyncio.to_thread(conv.messages, user.user_id, conversation_id)}


@router.patch("/{conversation_id}")
async def rename_conversation(conversation_id: str, body: Rename, user=Depends(current_user)):
    return await asyncio.to_thread(conv.rename, user.user_id, conversation_id, body.title)


@router.delete("/{conversation_id}")
async def delete_conversation(conversation_id: str, request: Request, confirm: bool = False, user=Depends(current_user)):
    """Permanent, so it needs an explicit confirmation from the student."""
    if not confirm:
        await asyncio.to_thread(conv.get, user.user_id, conversation_id)
        raise HTTPException(409, {"code": "confirmation_required", "message": "Deleting a conversation cannot be undone. Confirm it first."})
    await asyncio.to_thread(conv.delete, user.user_id, conversation_id)
    agent = agent_of(request)
    if agent.pool is not None:  # also drop the LangGraph checkpoint thread
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        await AsyncPostgresSaver(agent.pool).adelete_thread(conversation_id)
    await asyncio.to_thread(oversight.log, user.user_id, "student", "conversation_deleted", conversation_id=conversation_id)
    return {"ok": True}


def _record(user_id: int, conversation_id: str, tools: list[dict], escalation: dict | None) -> int | None:
    """Write what the assistant prepared, did or handed over to the activity log."""
    for t in tools:
        if t.get("ok") and (t.get("data") or {}).get("result") == "confirmation_required":
            oversight.log(user_id, "assistant", "action_prepared", tool=t["name"], action_id=t["data"].get("action_id"))
        elif t.get("ok") and t["name"] in WRITES:
            oversight.log(user_id, "assistant", "action_done", tool=t["name"])
    return oversight.open_escalation(user_id, conversation_id, escalation) if escalation else None


def _cards(tools: list[dict]) -> list[dict]:
    """Structured data the UI renders (program cards, comparison table, eligibility, approvals)."""
    cards = []
    for t in tools:
        if not t.get("ok") or not isinstance(t.get("data"), dict):
            continue
        d, name = t["data"], t["name"]
        if name == "program_search":
            cards.append({"type": "programs", "total": d.get("total_matches"), "filters": d.get("applied_filters"),
                          "programs": d.get("programs", [])})
        elif name == "get_program_details":
            cards.append({"type": "program_details", "programs": d.get("programs", [])})
        elif name == "program_comparison":
            cards.append({"type": "comparison", "data": d})
        elif name == "eligibility":
            cards.append({"type": "eligibility", "data": d})
        elif name == "application_readiness":
            cards.append({"type": "readiness", "programs": [{k: p.get(k) for k in ("program_id", "name", "university")} for p in d.get("programs", [])]})
        elif name in ("scholarship_search", "scholarship_match"):
            cards.append({"type": "scholarships", "items": d.get("matches") if name == "scholarship_match" else d.get("scholarships", []),
                          "not_eligible": d.get("not_eligible") or [], "closed_hidden": d.get("closed_hidden")})
        elif name == "recall_memory":
            cards.append({"type": "memory", "items": d.get("memories", [])})
        elif name == "read_document":
            cards.append({"type": "document", "data": {k: d.get(k) for k in ("file_name", "status", "quarantine_reasons")}})
        elif d.get("result") == "confirmation_required":
            cards.append({"type": "approval", "action_id": d.get("action_id"), "summary": d.get("summary"),
                          "expires_at": d.get("expires_at")})
        elif name in ("create_application", "get_application_status", "get_application_deadlines"):
            cards.append({"type": "application", "tool": name, "data": d})
    return cards


@router.post("/{conversation_id}/messages")
async def send_message(conversation_id: str, body: ChatIn, request: Request, user=Depends(current_user)):
    await asyncio.to_thread(conv.get, user.user_id, conversation_id)   # authorization before anything runs
    text = body.text.strip()
    autonomy = await asyncio.to_thread(oversight.autonomy, user.user_id)
    await asyncio.to_thread(conv.add_message, user.user_id, conversation_id, "user", text)
    agent = agent_of(request)
    fault = faults.parse(request.headers.get("x-studyqa-fault"))
    # Tests and the simulator name themselves, and then may only use the test share of the model's free limit.
    purpose = "test" if request.headers.get("x-studyqa-scenario") else "manual"
    scenario = (request.headers.get("x-studyqa-scenario") or "")[:40] or None if faults.enabled() else None

    async def events():
        final = None
        async for ev in agent.run_turn(user_id=user.user_id, student_id=user.student_id,
                                       conversation_id=conversation_id, text=text, fault=fault, scenario=scenario,
                                       autonomy=autonomy, purpose=purpose):
            if ev["type"] == "final":
                final = ev
                break
            yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
        tools = final.get("tools") or []
        meta = {"tools": [{k: t.get(k) for k in ("name", "arguments", "ok", "error", "duration_ms", "repairs")}
                          | {"held": isinstance(t.get("data"), dict) and t["data"].get("result") == "confirmation_required"} for t in tools],
                "cards": _cards(tools), "error": final.get("error"), "route": final.get("route"), "usage": final.get("usage") or {}, "extracted": final.get("extracted") or {}}
        try:
            number = await asyncio.to_thread(_record, user.user_id, conversation_id, tools, final.get("escalation"))
        except psycopg.Error as exc:  # the student still gets the answer; the failure is visible in monitoring
            log.error("oversight record failed type=%s", type(exc).__name__)
            telemetry.count("studyqa_oversight_failures")
            number = None
        if not final.get("escalation"):  # work handed to a person is not remembered as done
            try:
                await asyncio.to_thread(memory.remember, user.user_id, conversation_id, tools)
            except psycopg.Error as exc:
                log.error("memory write failed type=%s", type(exc).__name__)
                telemetry.count("studyqa_memory_failures")
        if final.get("escalation"):
            meta["cards"].append({"type": "escalation", "escalation_id": number, **final["escalation"]})
        saved = await asyncio.to_thread(conv.add_message, user.user_id, conversation_id, "assistant", final["content"], meta)
        yield f"data: {json.dumps({'type': 'final', 'message': saved}, ensure_ascii=False, default=str)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
