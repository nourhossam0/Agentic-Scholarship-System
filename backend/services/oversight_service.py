"""Autonomy setting, escalations and the append-only activity log. Every query is limited to one user."""
from __future__ import annotations

from psycopg.types.json import Jsonb

from mcp_server.db import get_connection
from mcp_server.errors import InvalidInput, NotFound

AUTONOMY = ("ask_first", "automatic")


def _row(r: dict) -> dict:
    return {k: (v.isoformat() if hasattr(v, "isoformat") else str(v) if k == "conversation_id" and v else v) for k, v in r.items()}


def log(user_id: int, actor: str, event: str, **details) -> None:
    with get_connection() as conn:
        conn.execute("INSERT INTO audit_log (user_id, actor, event, details) VALUES (%s, %s, %s, %s)", (user_id, actor, event, Jsonb(details)))


def activity(user_id: int, limit: int = 50) -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute("SELECT audit_id, actor, event, details, created_at FROM audit_log WHERE user_id = %s ORDER BY audit_id DESC LIMIT %s",
                            (user_id, limit)).fetchall()
    return [_row(r) for r in rows]


def autonomy(user_id: int) -> str:
    with get_connection() as conn:
        return conn.execute("SELECT autonomy FROM user_accounts WHERE user_id = %s", (user_id,)).fetchone()["autonomy"]


def set_autonomy(user_id: int, value: str) -> str:
    if value not in AUTONOMY:
        raise InvalidInput(f"autonomy must be one of {AUTONOMY}")
    with get_connection() as conn:
        conn.execute("UPDATE user_accounts SET autonomy = %s WHERE user_id = %s", (value, user_id))
    log(user_id, "student", "autonomy_changed", value=value)
    return value


def open_escalation(user_id: int, conversation_id: str, item: dict) -> int:
    with get_connection() as conn:
        new = conn.execute("INSERT INTO escalations (user_id, conversation_id, reason, details) VALUES (%s, %s, %s, %s) RETURNING escalation_id",
                           (user_id, conversation_id, item["reason"], Jsonb(item))).fetchone()["escalation_id"]
    log(user_id, "assistant", "escalation_opened", escalation_id=new, reason=item["reason"], observed=item["observed"], limit=item["limit"])
    return new


def escalations(user_id: int, limit: int = 50) -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute("""SELECT escalation_id, conversation_id, reason, details, status, resolution, created_at, resolved_at FROM escalations
                               WHERE user_id = %s ORDER BY status, escalation_id DESC LIMIT %s""", (user_id, limit)).fetchall()
    return [_row(r) for r in rows]


def resolve(user_id: int, escalation_id: int, resolution: str) -> dict:
    with get_connection() as conn:
        row = conn.execute("""UPDATE escalations SET status = 'resolved', resolution = %s, resolved_at = now()
                              WHERE escalation_id = %s AND user_id = %s AND status = 'open' RETURNING escalation_id, status""",
                           (resolution, escalation_id, user_id)).fetchone()
    if row is None:
        raise NotFound("Open review not found.")
    log(user_id, "student", "escalation_resolved", escalation_id=escalation_id)
    return row
