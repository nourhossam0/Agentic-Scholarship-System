"""Reviews waiting for a person, the activity log and the autonomy setting."""
from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..services import memory_service as memory
from ..services import oversight_service as service
from .deps import current_user

router = APIRouter(prefix="/api/oversight", tags=["oversight"])


class AutonomyIn(BaseModel):
    value: Literal["ask_first", "automatic"]


class ResolveIn(BaseModel):
    resolution: str = Field(..., min_length=1, max_length=500)


@router.get("")
async def overview(user=Depends(current_user)):
    return {"autonomy": await asyncio.to_thread(service.autonomy, user.user_id),
            "reviews": await asyncio.to_thread(service.escalations, user.user_id),
            "memories": await asyncio.to_thread(memory.recent, user.user_id, 50),
            "activity": await asyncio.to_thread(service.activity, user.user_id)}


@router.put("/autonomy")
async def change_autonomy(body: AutonomyIn, user=Depends(current_user)):
    return {"autonomy": await asyncio.to_thread(service.set_autonomy, user.user_id, body.value)}


@router.post("/reviews/{escalation_id}/resolve")
async def resolve(escalation_id: int, body: ResolveIn, user=Depends(current_user)):
    return await asyncio.to_thread(service.resolve, user.user_id, escalation_id, body.resolution.strip())


@router.delete("/memories/{memory_id}")
async def forget(memory_id: int, confirm: bool = False, user=Depends(current_user)):
    if not confirm:
        raise HTTPException(status_code=409, detail={"code": "confirmation_required", "message": "Deleting a memory is permanent. Send confirm=true."})
    await asyncio.to_thread(memory.forget, user.user_id, memory_id)
    await asyncio.to_thread(service.log, user.user_id, "student", "memory_deleted", memory_id=memory_id)
    return {"ok": True}
