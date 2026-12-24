"""Break and restore tools on demand. Available only when ENABLE_FAULT_INJECTION=true."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ai_agent import faults

router = APIRouter(prefix="/api/demo", tags=["demo"], include_in_schema=False)


class FaultIn(BaseModel):
    kind: str | None = Field(None, description="Omit to clear every fault")
    target: str = Field("*", max_length=60)
    ttl_seconds: int = Field(600, ge=1, le=3600)


def _guard() -> None:
    if not faults.enabled():
        raise HTTPException(404, {"code": "not_found", "message": "Unknown API route."})


@router.get("/faults")
async def show():
    _guard()
    return {"active": faults.current()}


@router.post("/faults")
async def change(body: FaultIn):
    _guard()
    try:
        faults.set_global(body.kind, body.target, body.ttl_seconds)
    except ValueError as exc:
        raise HTTPException(422, {"code": "invalid_input", "message": str(exc)}) from None
    return {"active": faults.current()}
