from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ..services import auth_service, student_service
from .deps import current_user

router = APIRouter(prefix="/api", tags=["students"])


class ProfileUpdate(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict, description="Profile fields to set (omitted fields are kept)")
    clear: list[str] = Field(default_factory=list, description="Fields to empty explicitly")
    unrestricted_add: list[str] = Field(default_factory=list)
    unrestricted_remove: list[str] = Field(default_factory=list)


class OnboardingIn(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict, description="Optional academic fields; any may be left out")


async def _profile_payload(student_id: int) -> dict:
    profile = await asyncio.to_thread(student_service.get_profile, student_id)
    return {"profile": profile, "summary": student_service.profile_summary(profile)}


@router.get("/profile")
async def get_profile(user=Depends(current_user)):
    return await _profile_payload(user.student_id) | {"onboarding_completed": user.onboarding_completed}


@router.put("/profile")
async def update_profile(body: ProfileUpdate, user=Depends(current_user)):
    result = None
    if body.values or body.clear:
        result = await asyncio.to_thread(student_service.update_profile, user.student_id, body.values, clear=body.clear)
        if result["action"] == "not_saved_invalid_fields":
            return {"saved": False, "invalid_fields": result["invalid_fields"]} | await _profile_payload(user.student_id)
    if body.unrestricted_add or body.unrestricted_remove:
        await asyncio.to_thread(student_service.set_unrestricted, user.student_id, body.unrestricted_add, body.unrestricted_remove)
    return {"saved": True, "invalid_fields": [], "warnings": (result or {}).get("warnings", [])} | await _profile_payload(user.student_id)


@router.post("/onboarding")
async def onboarding(body: OnboardingIn, user=Depends(current_user)):
    """Saves whatever the student filled in (everything optional) directly through the backend."""
    values = {k: v for k, v in body.values.items() if v not in (None, "", [])}
    if values:
        result = await asyncio.to_thread(student_service.update_profile, user.student_id, values)
        if result["action"] == "not_saved_invalid_fields":
            return {"saved": False, "invalid_fields": result["invalid_fields"]}
    await asyncio.to_thread(auth_service.mark_onboarding_completed, user.user_id)
    return {"saved": True, "invalid_fields": []} | await _profile_payload(user.student_id)
