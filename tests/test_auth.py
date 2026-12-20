"""Accounts, sessions and password storage (inside the rolled-back test transaction)."""
from __future__ import annotations

import pytest

from backend import security
from backend.services import auth_service
from mcp_server.errors import Conflict, InvalidInput


def test_register_hashes_password_and_creates_session(tx_conn):
    user, token = auth_service.register("Sara Ahmed", "Sara.Ahmed@Example.test", "s3cret-pass")
    row = tx_conn.execute("SELECT a.password_hash, s.email, s.name FROM user_accounts a JOIN students s USING (student_id) "
                          "WHERE a.user_id = %s", (user.user_id,)).fetchone()
    assert row["password_hash"].startswith("$argon2id$") and "s3cret-pass" not in row["password_hash"]
    assert row["email"] == "sara.ahmed@example.test" and row["name"] == "Sara Ahmed"
    stored = tx_conn.execute("SELECT token_hash FROM user_sessions WHERE user_id = %s", (user.user_id,)).fetchone()["token_hash"]
    assert stored != token and stored == security.token_hash(token)       # only an HMAC of the token is stored
    assert auth_service.resolve_session(token).student_id == user.student_id
    assert user.onboarding_completed is False


def test_unique_email_case_insensitive(tx_conn):
    auth_service.register("A One", "dup@example.test", "password1")
    with pytest.raises(Conflict):
        auth_service.register("A Two", "DUP@example.test", "password2")


@pytest.mark.parametrize("name,email,pw,field", [
    ("", "x@example.test", "password1", "full_name"),
    ("Ok Name", "not-an-email", "password1", "email"),
    ("Ok Name", "x@example.test", "short1", "password"),
    ("Ok Name", "x@example.test", "onlyletters", "password"),
])
def test_register_validation(tx_conn, name, email, pw, field):
    with pytest.raises(InvalidInput) as e:
        auth_service.register(name, email, pw)
    assert e.value.details["field"] == field


def test_login_logout(tx_conn):
    auth_service.register("Login User", "login@example.test", "correct-horse1")
    with pytest.raises(auth_service.AuthError):
        auth_service.login("login@example.test", "wrong-password1")
    with pytest.raises(auth_service.AuthError):
        auth_service.login("nobody@example.test", "correct-horse1")
    user, token = auth_service.login("LOGIN@example.test", "correct-horse1")
    assert auth_service.resolve_session(token).user_id == user.user_id
    auth_service.logout(token)
    assert auth_service.resolve_session(token) is None
    assert auth_service.resolve_session("forged-token") is None
    assert auth_service.resolve_session(None) is None


def test_expired_session_rejected(tx_conn):
    user, token = auth_service.register("Exp User", "exp@example.test", "password-1")
    tx_conn.execute("UPDATE user_sessions SET created_at = now() - interval '9 days', expires_at = now() - interval '1 day' "
                    "WHERE user_id = %s", (user.user_id,))
    assert auth_service.resolve_session(token) is None
