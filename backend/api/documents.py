"""The student's own files. Every route uses the student of the session, never an id from the request."""
from __future__ import annotations

import asyncio
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..services import document_service as documents
from ..services import oversight_service as oversight
from .deps import current_user

router = APIRouter(prefix="/api/documents", tags=["documents"])


async def _body(request: Request) -> bytes:
    """The raw file. Reading stops at the limit, so a huge upload cannot fill the memory."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > documents.MAX_BYTES:
            raise HTTPException(status_code=413, detail={"code": "too_large", "message": "The file is larger than 5 MB."})
    return bytes(data)


@router.get("")
async def listing(user=Depends(current_user)):
    return await asyncio.to_thread(documents.listing, user.student_id)


@router.post("", status_code=201)
async def upload(request: Request, document_type: str, file_name: str, program_id: int | None = None, replaces: int | None = None, user=Depends(current_user)):
    row = await asyncio.to_thread(documents.save, user.student_id, document_type=document_type, file_name=file_name,
                                  content=await _body(request), program_id=program_id, replaces=replaces)
    await asyncio.to_thread(oversight.log, user.user_id, "student", "document_replaced" if replaces else "document_uploaded", value=document_type)
    return row


@router.get("/{document_id}/file")
async def file(document_id: int, user=Depends(current_user)):
    row = await asyncio.to_thread(documents.content, user.student_id, document_id)
    return Response(row["content"], media_type=row["media_type"], headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(row['file_name'])}", "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


class ConfirmIn(BaseModel):
    fields: list[str] = Field(default_factory=list, description="Values from the file to save in the profile")


@router.post("/{document_id}/confirm")
async def confirm(document_id: int, body: ConfirmIn, user=Depends(current_user)):
    return await asyncio.to_thread(documents.confirm, user.student_id, document_id, body.fields)


@router.delete("/{document_id}")
async def delete(document_id: int, confirm: bool = False, user=Depends(current_user)):
    if not confirm:
        raise HTTPException(status_code=409, detail={"code": "confirmation_required", "message": "Deleting a file is permanent. Send confirm=true."})
    await asyncio.to_thread(documents.delete, user.student_id, document_id)
    await asyncio.to_thread(oversight.log, user.user_id, "student", "document_deleted")
    return {"deleted": True}
