from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from ..services import auth_service
from .deps import COOKIE, current_user

router = APIRouter(prefix="/api/auth", tags=["auth"])
SECURE_COOKIE = os.getenv("COOKIE_SECURE", "false").lower() == "true"


class RegisterIn(BaseModel):
    full_name: str = Field(..., max_length=120)
    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=128)
    password_confirm: str = Field(..., max_length=128)


class LoginIn(BaseModel):
    email: str = Field(..., max_length=254)
    password: str = Field(..., max_length=128)


def _set_cookie(resp: Response, token: str) -> None:
    resp.set_cookie(COOKIE, token, httponly=True, samesite="lax", secure=SECURE_COOKIE,
                    max_age=auth_service.SESSION_DAYS * 86400, path="/")


def _user(u) -> dict:
    return {"user_id": u.user_id, "name": u.name, "email": u.email, "onboarding_completed": u.onboarding_completed}


@router.post("/register", status_code=201)
async def register(body: RegisterIn, response: Response):
    if body.password != body.password_confirm:
        from mcp_server.errors import InvalidInput
        raise InvalidInput("Passwords do not match.", field="password_confirm")
    user, token = await asyncio.to_thread(auth_service.register, body.full_name, body.email, body.password)
    _set_cookie(response, token)
    return {"user": _user(user)}


@router.post("/login")
async def login(body: LoginIn, response: Response):
    auth_service.check_attempts(body.email)
    user, token = await asyncio.to_thread(auth_service.login, body.email, body.password)
    auth_service.clear_attempts(body.email)
    _set_cookie(response, token)
    return {"user": _user(user)}


@router.post("/logout")
async def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        await asyncio.to_thread(auth_service.logout, token)
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
async def me(user=Depends(current_user)):
    return {"user": _user(user)}
