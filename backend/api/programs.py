"""Program explorer, details, comparison and application tracking pages.

These pages call the SAME MCP tools as the agent (through the shared MCP client), without the
LLM. The authenticated student is injected by the adapter; confirmation needs the approve route."""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..services import oversight_service as oversight
from .deps import agent_of, current_user

router = APIRouter(prefix="/api", tags=["programs"])

_STATUS = {"invalid_input": 422, "invalid_arguments": 422, "unsupported_filter": 422, "not_found": 404, "conflict": 409,
           "transition_not_allowed": 409, "authorization_failed": 403, "database_unavailable": 503,
           "mcp_unavailable": 503, "tool_timeout": 504}


async def _call(request: Request, name: str, args: dict, student_id: int) -> Any:
    r = await agent_of(request).call_tool_direct(name, args, student_id)
    if not r["ok"]:
        err = r["error"] or {"code": "tool_error", "message": "Tool failed"}
        raise HTTPException(status_code=_STATUS.get(err.get("code"), 502), detail=err)
    return r["data"]


class SearchIn(BaseModel):
    filters: dict[str, Any] = Field(default_factory=dict)


@router.post("/programs/search")
async def search(body: SearchIn, request: Request, user=Depends(current_user)):
    return await _call(request, "program_search", body.filters, user.student_id)


@router.get("/programs/{program_id}")
async def details(program_id: int, request: Request, user=Depends(current_user)):
    return await _call(request, "get_program_details", {"program_ids": [program_id]}, user.student_id)


@router.get("/programs/{program_id}/eligibility")
async def eligibility(program_id: int, request: Request, user=Depends(current_user)):
    return await _call(request, "eligibility", {"program_id": program_id}, user.student_id)


@router.get("/programs/{program_id}/readiness")
async def readiness(program_id: int, request: Request, user=Depends(current_user)):
    data = await _call(request, "application_readiness", {"program_ids": [program_id]}, user.student_id)
    return data["programs"][0]


@router.get("/readiness")
async def closest_programs(request: Request, country: str | None = None, document_type: str | None = None, user=Depends(current_user)):
    args = {k: v for k, v in {"country": country, "document_type": document_type}.items() if v}
    return await _call(request, "application_readiness", args | {"limit": 20}, user.student_id)


@router.post("/scholarships/search")
async def scholarships(body: SearchIn, request: Request, user=Depends(current_user)):
    return await _call(request, "scholarship_search", body.filters, user.student_id)


@router.post("/scholarships/match")
async def match_scholarships(body: SearchIn, request: Request, user=Depends(current_user)):
    return await _call(request, "scholarship_match", body.filters, user.student_id)


class CompareIn(BaseModel):
    program_ids: list[int]
    preferences: dict[str, Any] | None = None


@router.post("/programs/compare")
async def compare(body: CompareIn, request: Request, user=Depends(current_user)):
    args = {"program_ids": body.program_ids} | ({"preferences": body.preferences} if body.preferences else {})
    return await _call(request, "program_comparison", args, user.student_id)


@router.get("/applications")
async def applications(request: Request, user=Depends(current_user)):
    return await _call(request, "get_application_deadlines", {"include_closed": True}, user.student_id)


class CreateApp(BaseModel):
    program_id: int
    required_documents: list[str] = Field(default_factory=list)
    notes: str | None = None


@router.post("/applications", status_code=201)
async def create_application(body: CreateApp, request: Request, user=Depends(current_user)):
    return await _call(request, "create_application", body.model_dump(exclude_none=True), user.student_id)


@router.get("/applications/{application_id}")
async def application(application_id: int, request: Request, user=Depends(current_user)):
    return await _call(request, "get_application_status", {"application_id": application_id}, user.student_id)


class StatusIn(BaseModel):
    new_status: str
    note: str | None = None


@router.post("/applications/{application_id}/status")
async def change_status(application_id: int, body: StatusIn, request: Request, user=Depends(current_user)):
    return await _call(request, "update_application_status",
                       {"application_id": application_id, **body.model_dump(exclude_none=True)}, user.student_id)


class DocIn(BaseModel):
    operation: str
    document_type: str | None = None
    file_reference: str | None = None
    verified_by: str | None = None
    notes: str | None = None


@router.post("/applications/{application_id}/documents")
async def documents(application_id: int, body: DocIn, request: Request, user=Depends(current_user)):
    return await _call(request, "manage_application_documents",
                       {"application_id": application_id, **body.model_dump(exclude_none=True)}, user.student_id)


@router.post("/actions/{action_id}/approve")
async def approve(action_id: str, request: Request, user=Depends(current_user)):
    """The ONLY path that executes a sensitive change: an authenticated click by the student."""
    r = await agent_of(request).approve_action(user.student_id, action_id)
    if not r["ok"]:
        raise HTTPException(status_code=_STATUS.get(r["error"].get("code"), 400), detail=r["error"])
    await asyncio.to_thread(oversight.log, user.user_id, "student", "action_approved", action_id=action_id, tool=(r["data"] or {}).get("tool", "update_application_status"))
    return r["data"]


@router.post("/actions/{action_id}/cancel")
async def cancel(action_id: str, request: Request, user=Depends(current_user)):
    r = await agent_of(request).cancel_action(user.student_id, action_id)
    if not r["ok"]:
        raise HTTPException(status_code=_STATUS.get(r["error"].get("code"), 400), detail=r["error"])
    await asyncio.to_thread(oversight.log, user.user_id, "student", "action_cancelled", action_id=action_id)
    return r["data"]
