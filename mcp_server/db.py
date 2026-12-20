"""PostgreSQL connection handling (psycopg 3, same DATABASE_URL as the rest of the project)."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from .config import get_settings
from .errors import DatabaseUnavailable

# Tests replace this with a factory that hands out one transaction-wrapped connection.
_connection_factory: Callable[[], psycopg.Connection] | None = None


def set_connection_factory(factory: Callable[[], psycopg.Connection] | None) -> None:
    global _connection_factory
    _connection_factory = factory


def connect() -> psycopg.Connection:
    s = get_settings()
    if not s.database_url:
        raise DatabaseUnavailable("DATABASE_URL is not set. Add it to .env (see .env.example).")
    try:
        return psycopg.connect(s.database_url, connect_timeout=s.connect_timeout_s, row_factory=dict_row)
    except psycopg.OperationalError as exc:
        # Never echo the exception text: libpq messages can include the connection string.
        raise DatabaseUnavailable(
            "Could not connect to PostgreSQL. Check that the server is running and DATABASE_URL is correct.",
            reason=type(exc).__name__) from None


@contextmanager
def get_connection() -> Iterator[psycopg.Connection]:
    """Yield a connection; commit on success, roll back on error, always close.

    With a test factory installed the connection is shared and owned by the test, so it is
    neither committed nor closed here (work is wrapped in a savepoint instead)."""
    if _connection_factory is not None:
        conn = _connection_factory()
        with conn.transaction():
            yield conn
        return
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
