"""Test fixtures.

Isolation strategy: every test gets ONE connection whose transaction is rolled back at the end.
All business-logic writes go through mcp_server.db.get_connection, which uses savepoints on that
connection, so test students/applications never become visible to other sessions and nothing is
committed. The real university/program rows are only read. (Identity sequences still advance on
rolled-back inserts, which can leave gaps in future ids; that is a PostgreSQL property.)
"""
from __future__ import annotations

import os
import sys
import tempfile
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Several tests commit accounts, so they only ever run against an explicit, disposable database.
# Without TEST_DATABASE_URL the database is disabled here (.env cannot override an existing value).
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "")
os.environ["LLM_API_KEY"] = ""   # tests never spend hosted-model quota, whatever .env says
os.environ["LLM_USAGE_FILE"] = str(Path(tempfile.mkdtemp(prefix="studyqa-usage-")) / "usage.jsonl")   # never the real request log
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-not-for-production-use")

from mcp_server import db  # noqa: E402
from mcp_server.config import get_settings  # noqa: E402


def _db_available() -> bool:
    url = get_settings().database_url
    if not url:
        return False
    try:
        psycopg.connect(url, connect_timeout=3).close()
        return True
    except psycopg.OperationalError:
        return False


DB_AVAILABLE = _db_available()
requires_db = pytest.mark.skipif(not DB_AVAILABLE, reason="PostgreSQL (DATABASE_URL) not reachable")


@pytest.fixture
def tx_conn():
    if not DB_AVAILABLE:
        pytest.skip("PostgreSQL (DATABASE_URL) not reachable")
    conn = psycopg.connect(get_settings().database_url, row_factory=dict_row)
    conn.execute("SELECT 1")  # open the outer transaction so inner transaction() blocks become savepoints
    db.set_connection_factory(lambda: conn)
    try:
        yield conn
    finally:
        db.set_connection_factory(None)
        conn.rollback()
        conn.close()


@pytest.fixture
def make_student(tx_conn):
    def _make(**fields) -> int:
        data = {"name": "Test Student", "email": f"test-{uuid.uuid4().hex[:10]}@example.test", **fields}
        cols = list(data)
        row = tx_conn.execute(f"INSERT INTO students ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) RETURNING student_id",
                              [data[c] for c in cols]).fetchone()
        return row["student_id"]
    return _make


TEST_DOMAIN = "studyqa.test"


def cleanup_test_accounts(emails: list[str]) -> None:
    """Delete ONLY the accounts a test created (unique @studyqa.test emails). ON DELETE CASCADE
    removes their sessions, conversations, messages, applications and pending actions; their
    LangGraph checkpoint threads are removed by conversation id."""
    if not emails:
        return
    with psycopg.connect(get_settings().database_url) as conn:
        ids = [r[0] for r in conn.execute(
            "SELECT c.conversation_id::text FROM conversations c JOIN user_accounts a USING (user_id) JOIN students s USING (student_id) "
            "WHERE s.email = ANY(%s)", (emails,))]
        if ids and conn.execute("SELECT to_regclass('public.checkpoints') IS NOT NULL").fetchone()[0]:
            for t in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                conn.execute(f"DELETE FROM {t} WHERE thread_id = ANY(%s)", (ids,))
        conn.execute("DELETE FROM students WHERE email = ANY(%s) AND email LIKE %s", (emails, f"%@{TEST_DOMAIN}"))


@pytest.fixture
def test_emails():
    created: list[str] = []
    yield created
    cleanup_test_accounts(created)


def new_test_email(store: list[str]) -> str:
    e = f"pytest-{uuid.uuid4().hex[:12]}@{TEST_DOMAIN}"
    store.append(e)
    return e


@pytest.fixture
def program_ids(tx_conn):
    """Real program ids (read-only use)."""
    rows = tx_conn.execute("SELECT program_id FROM programs ORDER BY program_id LIMIT 5").fetchall()
    return [r["program_id"] for r in rows]


def pytest_configure(config):
    config.addinivalue_line("markers", "llm: needs the local Ollama model (skipped when unavailable)")

