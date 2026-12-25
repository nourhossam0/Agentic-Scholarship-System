"""Registration, login, logout and session resolution. Identity always comes from here,
never from the LLM."""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import psycopg

from mcp_server.db import get_connection
from mcp_server.errors import AdmissionError, Conflict, InvalidInput

from .. import security

SESSION_DAYS = int(os.getenv("SESSION_LIFETIME_DAYS", "7"))
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


class AuthError(AdmissionError):
    code = "authentication_failed"


@dataclass(frozen=True)
class CurrentUser:
    user_id: int
    student_id: int
    name: str
    email: str
    onboarding_completed: bool


def _validate_credentials(email: str, password: str) -> str:
    email = (email or "").strip().lower()
    if not _EMAIL.match(email):
        raise InvalidInput("Enter a valid email address.", field="email")
    if not (8 <= len(password or "") <= 128):
        raise InvalidInput("Password must be 8 to 128 characters.", field="password")
    if password.isdigit() or password.isalpha():
        raise InvalidInput("Password must mix letters with numbers or symbols.", field="password")
    return email


def register(full_name: str, email: str, password: str) -> tuple[CurrentUser, str]:
    name = " ".join((full_name or "").split())
    if not (2 <= len(name) <= 120):
        raise InvalidInput("Enter your full name (2-120 characters).", field="full_name")
    email = _validate_credentials(email, password)
    pw_hash = security.hash_password(password)
    with get_connection() as conn:
        try:
            with conn.transaction():
                sid = conn.execute("INSERT INTO students (name, email, created_at, updated_at) VALUES (%s, %s, now(), now()) "
                                   "RETURNING student_id", (name, email)).fetchone()["student_id"]
                uid = conn.execute("INSERT INTO user_accounts (student_id, password_hash) VALUES (%s, %s) RETURNING user_id",
                                   (sid, pw_hash)).fetchone()["user_id"]
        except psycopg.errors.UniqueViolation:
            raise Conflict("An account with this email already exists.", field="email") from None
        token = _new_session(conn, uid)
    return CurrentUser(uid, sid, name, email, False), token


class TooManyAttempts(AdmissionError):
    code = "too_many_attempts"


MAX_ATTEMPTS, WINDOW_SECONDS = 5, 300
_attempts: dict[str, list[float]] = {}   # in memory: the app runs as one process


def check_attempts(email: str) -> None:
    """Count this try before the password is checked, so that many tries at once cannot slip through.

    Unknown addresses are counted too, so the answer does not show which accounts exist.
    """
    now, key = time.monotonic(), (email or "").strip().lower()
    if len(_attempts) > 10_000:
        for old in [k for k, v in _attempts.items() if now - v[-1] > WINDOW_SECONDS]:
            del _attempts[old]
    recent = [t for t in _attempts.get(key, []) if now - t < WINDOW_SECONDS]
    if len(recent) >= MAX_ATTEMPTS:
        raise TooManyAttempts("Too many attempts. Try again in a few minutes.")
    _attempts[key] = recent + [now]


def clear_attempts(email: str) -> None:
    _attempts.pop((email or "").strip().lower(), None)


def login(email: str, password: str) -> tuple[CurrentUser, str]:
    email = (email or "").strip().lower()
    with get_connection() as conn:
        row = conn.execute(
            """SELECT a.user_id, a.student_id, a.password_hash, a.onboarding_completed_at, s.name, s.email
               FROM user_accounts a JOIN students s USING (student_id) WHERE lower(s.email) = %s""", (email,)).fetchone()
        if not security.verify_password(row["password_hash"] if row else None, password or ""):
            raise AuthError("Email or password is incorrect.")
        if security.needs_rehash(row["password_hash"]):
            conn.execute("UPDATE user_accounts SET password_hash = %s WHERE user_id = %s",
                         (security.hash_password(password), row["user_id"]))
        conn.execute("UPDATE user_accounts SET last_login_at = now() WHERE user_id = %s", (row["user_id"],))
        token = _new_session(conn, row["user_id"])
    return CurrentUser(row["user_id"], row["student_id"], row["name"], row["email"], row["onboarding_completed_at"] is not None), token


def _new_session(conn, user_id: int) -> str:
    token = security.new_session_token()
    conn.execute("INSERT INTO user_sessions (user_id, token_hash, expires_at) VALUES (%s, %s, %s)",
                 (user_id, security.token_hash(token), datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)))
    return token


def logout(token: str) -> None:
    with get_connection() as conn:
        conn.execute("UPDATE user_sessions SET revoked_at = now() WHERE token_hash = %s AND revoked_at IS NULL",
                     (security.token_hash(token),))


def resolve_session(token: str | None) -> CurrentUser | None:
    if not token or len(token) > 200:
        return None
    with get_connection() as conn:
        row = conn.execute(
            """SELECT a.user_id, a.student_id, a.onboarding_completed_at, s.name, s.email, us.session_id
               FROM user_sessions us JOIN user_accounts a USING (user_id) JOIN students s USING (student_id)
               WHERE us.token_hash = %s AND us.revoked_at IS NULL AND us.expires_at > now()""",
            (security.token_hash(token),)).fetchone()
        if row is None:
            return None
        conn.execute("UPDATE user_sessions SET last_seen_at = now() WHERE session_id = %s", (row["session_id"],))
    return CurrentUser(row["user_id"], row["student_id"], row["name"], row["email"], row["onboarding_completed_at"] is not None)


def mark_onboarding_completed(user_id: int) -> None:
    with get_connection() as conn:
        conn.execute("UPDATE user_accounts SET onboarding_completed_at = coalesce(onboarding_completed_at, now()), "
                     "updated_at = now() WHERE user_id = %s", (user_id,))
