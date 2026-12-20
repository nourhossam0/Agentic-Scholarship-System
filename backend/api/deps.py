"""Shared API dependencies: authenticated user from the session cookie, CSRF header check."""
from __future__ import annotations

import asyncio

from fastapi import Depends, HTTPException, Request

from ..services import auth_service
from ..services.auth_service import CurrentUser

COOKIE = "studyqa_session"
CSRF_HEADER = "x-studyqa-request"   # custom header: cross-site forms cannot send it


async def current_user(request: Request) -> CurrentUser:
    user = await asyncio.to_thread(auth_service.resolve_session, request.cookies.get(COOKIE))
    if user is None:
        raise HTTPException(status_code=401, detail={"code": "not_authenticated", "message": "Please log in."})
    return user


async def csrf_protect(request: Request) -> None:
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.headers.get(CSRF_HEADER) != "1":
        raise HTTPException(status_code=403, detail={"code": "csrf", "message": "Missing request header."})


def agent_of(request: Request):
    return request.app.state.agent


AuthUser = Depends(current_user)
