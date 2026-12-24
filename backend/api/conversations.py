"""Conversations and the streaming chat endpoint."""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ai_agent import faults

from ..services import conversation_service as conv
from .deps import agent_of, current_user

router = APIRouter(prefix="/api/conversations", tags=["conversations"])
log = logging.getLogger("studyqa.chat")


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
async def delete_conversation(conversation_id: str, request: Request, user=Depends(current_user)):
    await asyncio.to_thread(conv.delete, user.user_id, conversation_id)
    agent = agent_of(request)
    if agent.pool is not None:  # also drop the LangGraph checkpoint thread
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        await AsyncPostgresSaver(agent.pool).adelete_thread(conversation_id)
    return {"ok": True}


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
        elif name in ("scholarship_search", "scholarship_match"):
            cards.append({"type": "scholarships", "items": d.get("matches") if name == "scholarship_match" else d.get("scholarships", []),
                          "not_eligible": d.get("not_eligible") or [], "closed_hidden": d.get("closed_hidden")})
        elif name == "update_application_status" and d.get("result") == "confirmation_required":
            cards.append({"type": "approval", "action_id": d.get("action_id"), "summary": d.get("summary"),
                          "expires_at": d.get("expires_at")})
        elif name in ("create_application", "get_application_status", "get_application_deadlines"):
            cards.append({"type": "application", "tool": name, "data": d})
    return cards


@router.post("/{conversation_id}/messages")
async def send_message(conversation_id: str, body: ChatIn, request: Request, user=Depends(current_user)):
    await asyncio.to_thread(conv.get, user.user_id, conversation_id)   # authorization before anything runs
    text = body.text.strip()
    await asyncio.to_thread(conv.add_message, user.user_id, conversation_id, "user", text)
    agent = agent_of(request)
    fault = faults.parse(request.headers.get("x-studyqa-fault"))
    scenario = (request.headers.get("x-studyqa-scenario") or "")[:40] or None if faults.enabled() else None

    async def events():
        final = None
        async for ev in agent.run_turn(user_id=user.user_id, student_id=user.student_id,
                                       conversation_id=conversation_id, text=text, fault=fault, scenario=scenario):
            if ev["type"] == "final":
                final = ev
                break
            yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
        tools = final.get("tools") or []
        meta = {"tools": [{k: t.get(k) for k in ("name", "arguments", "ok", "error", "duration_ms", "repairs")} for t in tools],
                "cards": _cards(tools), "error": final.get("error"), "extracted": final.get("extracted") or {}}
        saved = await asyncio.to_thread(conv.add_message, user.user_id, conversation_id, "assistant", final["content"], meta)
        yield f"data: {json.dumps({'type': 'final', 'message': saved}, ensure_ascii=False, default=str)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
