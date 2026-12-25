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


def _post(calls):
    """Send requests to the real app without starting the assistant."""
    import asyncio

    import httpx

    from backend.main import app

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test", headers={"x-studyqa-request": "1"}) as client:
            return [await client.request(method, path, json=body) for method, path, body in calls]
    return asyncio.run(go())


def test_password_guesses_are_limited(monkeypatch):
    def login(email, password):
        if password != "right-pass1":
            raise auth_service.AuthError("Email or password is incorrect.")
        return auth_service.CurrentUser(1, 1, "A", email, True), "token"
    monkeypatch.setattr(auth_service, "login", login)
    monkeypatch.setattr(auth_service, "_attempts", {})
    attempt = lambda email, password: ("POST", "/api/auth/login", {"email": email, "password": password})  # noqa: E731
    wrong, right = attempt("victim@example.test", "guess"), attempt("victim@example.test", "right-pass1")

    replies = _post([wrong] * 5 + [attempt(" Victim@Example.test ", "guess"), right, attempt("other@example.test", "right-pass1")])
    assert [r.status_code for r in replies] == [401] * 5 + [429, 429, 200]   # also the right password waits, other accounts do not
    assert replies[5].json()["error"]["code"] == "too_many_attempts"

    auth_service._attempts["victim@example.test"] = [t - auth_service.WINDOW_SECONDS for t in auth_service._attempts["victim@example.test"]]
    assert [r.status_code for r in _post([wrong] * 4 + [right] + [wrong] * 5)] == [401] * 4 + [200] + [401] * 5   # success clears the count


def test_pages_carry_browser_protection():
    page, script, missing = _post([("GET", "/", None), ("GET", "/static/app.js", None), ("GET", "/api/none", None)])
    for reply in (page, script, missing):
        assert "script-src" not in reply.headers["content-security-policy"] and "default-src 'self'" in reply.headers["content-security-policy"]
        assert reply.headers["x-frame-options"] == "DENY" and reply.headers["x-content-type-options"] == "nosniff"
    assert "<script>" not in page.text   # an inline script would be blocked
