"""Conversations and messages. Every function checks that the conversation belongs to user_id."""
from __future__ import annotations

import uuid

import psycopg
from psycopg.types.json import Jsonb

from mcp_server.db import get_connection
from mcp_server.errors import InvalidInput, NotFound


def _uuid(conversation_id: str) -> str:
    try:
        return str(uuid.UUID(str(conversation_id)))
    except ValueError:
        raise NotFound("Conversation not found.") from None


def create(user_id: int, title: str | None = None) -> dict:
    with get_connection() as conn:
        row = conn.execute("INSERT INTO conversations (user_id, title) VALUES (%s, %s) RETURNING conversation_id::text, title, "
                           "created_at, updated_at", (user_id, (title or "New conversation")[:120])).fetchone()
    return _row(row)


def _row(r: dict) -> dict:
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()}


def list_for_user(user_id: int, limit: int = 50) -> list[dict]:
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT c.conversation_id::text, c.title, c.created_at, c.updated_at,
                      (SELECT left(m.content, 140) FROM messages m WHERE m.conversation_id = c.conversation_id
                       ORDER BY m.message_id DESC LIMIT 1) AS last_message,
                      (SELECT count(*) FROM messages m WHERE m.conversation_id = c.conversation_id) AS message_count
               FROM conversations c WHERE c.user_id = %s ORDER BY c.updated_at DESC LIMIT %s""", (user_id, limit)).fetchall()
    return [_row(r) for r in rows]


def get(user_id: int, conversation_id: str) -> dict:
    with get_connection() as conn:
        row = conn.execute("SELECT conversation_id::text, title, created_at, updated_at FROM conversations "
                           "WHERE conversation_id = %s AND user_id = %s", (_uuid(conversation_id), user_id)).fetchone()
    if row is None:  # same answer for "missing" and "someone else's"
        raise NotFound("Conversation not found.")
    return _row(row)


def messages(user_id: int, conversation_id: str) -> list[dict]:
    get(user_id, conversation_id)
    with get_connection() as conn:
        rows = conn.execute("SELECT message_id, role, content, metadata, created_at FROM messages WHERE conversation_id = %s "
                            "ORDER BY message_id", (_uuid(conversation_id),)).fetchall()
    return [_row(r) for r in rows]


def add_message(user_id: int, conversation_id: str, role: str, content: str, metadata: dict | None = None) -> dict:
    if role not in ("user", "assistant"):
        raise InvalidInput("role must be user or assistant")
    get(user_id, conversation_id)
    with get_connection() as conn:
        row = conn.execute("INSERT INTO messages (conversation_id, role, content, metadata) VALUES (%s, %s, %s, %s) "
                           "RETURNING message_id, role, content, metadata, created_at",
                           (_uuid(conversation_id), role, content, Jsonb(metadata or {}))).fetchone()
        conn.execute("UPDATE conversations SET updated_at = now(), title = CASE WHEN title = 'New conversation' AND %s = 'user' "
                     "THEN left(%s, 60) ELSE title END WHERE conversation_id = %s",
                     (role, " ".join(content.split()), _uuid(conversation_id)))
    return _row(row)


def rename(user_id: int, conversation_id: str, title: str) -> dict:
    get(user_id, conversation_id)
    title = " ".join((title or "").split())[:120]
    if not title:
        raise InvalidInput("Title cannot be empty.")
    with get_connection() as conn:
        conn.execute("UPDATE conversations SET title = %s WHERE conversation_id = %s", (title, _uuid(conversation_id)))
    return get(user_id, conversation_id)


def delete(user_id: int, conversation_id: str) -> None:
    get(user_id, conversation_id)
    with get_connection() as conn:
        conn.execute("DELETE FROM conversations WHERE conversation_id = %s AND user_id = %s", (_uuid(conversation_id), user_id))


def recent_searches(user_id: int, limit: int = 5, exclude_conversation: str | None = None) -> list[dict]:
    """Filters of the student's recent program searches in OTHER conversations (for "like yesterday")."""
    try:
        with get_connection() as conn:
            rows = conn.execute(
                """SELECT m.created_at, c.title, t.tool -> 'arguments' AS arguments
                   FROM messages m JOIN conversations c USING (conversation_id)
                   CROSS JOIN LATERAL jsonb_array_elements(coalesce(m.metadata -> 'tools', '[]'::jsonb)) AS t(tool)
                   WHERE c.user_id = %s AND m.role = 'assistant' AND t.tool ->> 'name' = 'program_search'
                     AND (t.tool ->> 'ok')::boolean AND (%s::uuid IS NULL OR c.conversation_id <> %s::uuid)
                   ORDER BY m.message_id DESC LIMIT %s""",
                (user_id, exclude_conversation, exclude_conversation, limit)).fetchall()
    except psycopg.Error:
        return []
    return [{"when": r["created_at"].date().isoformat(), "conversation": r["title"], "filters": r["arguments"]} for r in rows]
