"""Profiles, preferences, conversations and isolation (rolled-back transaction)."""
from __future__ import annotations

import asyncio

import pytest
from psycopg.types.json import Jsonb

from ai_agent import local_tools
from backend.services import auth_service, conversation_service as conv, student_service
from mcp_server.errors import NotFound


@pytest.fixture
def user(tx_conn):
    return auth_service.register("Profile User", "profile@example.test", "password-1")[0]


def test_partial_onboarding_and_update_preserves(user):
    r = student_service.update_profile(user.student_id, {"gpa": "3.4", "bachelor_field": "Computer Science"})
    assert r["action"] == "updated"
    p = student_service.get_profile(user.student_id)
    assert p["gpa"] == 3.4 and p["gpa_scale"] is None and p["university_name"] is None   # unknown stays unknown
    student_service.update_profile(user.student_id, {"age": 24})
    p = student_service.get_profile(user.student_id)
    assert p["gpa"] == 3.4 and p["age"] == 24
    s = student_service.profile_summary(p)
    assert "gpa_scale" in s["unknown"] and s["known"]["bachelor_field"] == "Computer Science"


def test_invalid_values_not_saved(user):
    r = student_service.update_profile(user.student_id, {"gpa": "abc", "age": 9})
    assert r["action"] == "not_saved_invalid_fields"
    assert {i["field"] for i in r["invalid_fields"]} == {"gpa", "age"}


def test_unrestricted_preferences(user):
    student_service.update_profile(user.student_id, {"preferred_countries": ["Germany"]})
    student_service.set_unrestricted(user.student_id, add=["country", "budget"])
    p = student_service.get_profile(user.student_id)
    assert p["unrestricted_preferences"] == ["budget", "country"] and p["preferred_countries"] is None
    s = student_service.profile_summary(p)
    assert "preferred_countries" not in s["unknown"] and "country" in s["unrestricted"]
    student_service.update_profile(user.student_id, {"preferred_countries": ["UK"]})   # concrete value lifts "any"
    assert student_service.get_profile(user.student_id)["unrestricted_preferences"] == ["budget"]


def test_chat_extraction_save_and_correction_rules(user):
    ok, data, err, _, _ = asyncio.run(local_tools.save_student_information(
        user.student_id, {"bachelor_field": "Computer Science", "gpa": 3.4, "gpa_scale": 4}))
    assert ok and data["saved"] == {"bachelor_field": "Computer Science", "gpa": 3.4, "gpa_scale": 4.0}
    ok, data, _, _, _ = asyncio.run(local_tools.save_student_information(user.student_id, {"gpa": 3.7}))
    assert data["needs_confirmation"] == [{"field": "gpa", "current": 3.4, "new": 3.7}] and not data["saved"]
    assert student_service.get_profile(user.student_id)["gpa"] == 3.4                 # not overwritten silently
    ok, data, _, _, _ = asyncio.run(local_tools.save_student_information(user.student_id, {"gpa": 3.7, "is_correction": True}))
    assert data["saved"] == {"gpa": 3.7}
    ok, data, _, repairs, _ = asyncio.run(local_tools.save_student_information(user.student_id, {"unrestricted": ["country"], "gpa_scale": None}))
    assert ok and "country" in data["unrestricted"]
    assert student_service.get_profile(user.student_id)["gpa_scale"] == 4.0          # null never overwrites
    ok, _, err, _, _ = asyncio.run(local_tools.save_student_information(user.student_id, {"gpa": "high"}))
    assert not ok and err["code"] == "invalid_arguments"


def test_conversations_and_isolation(tx_conn, user):
    other = auth_service.register("Other User", "other@example.test", "password-2")[0]
    c = conv.create(user.user_id)
    conv.add_message(user.user_id, c["conversation_id"], "user", "عايز ماجستير علوم حاسب في ألمانيا")
    conv.add_message(user.user_id, c["conversation_id"], "assistant", "Here are programs",
                     {"tools": [{"name": "program_search", "ok": True, "arguments": {"field": "Computer Science", "country": "Germany"}}]})
    msgs = conv.messages(user.user_id, c["conversation_id"])
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert conv.get(user.user_id, c["conversation_id"])["title"].startswith("عايز ماجستير")
    for fn in (lambda: conv.get(other.user_id, c["conversation_id"]), lambda: conv.messages(other.user_id, c["conversation_id"]),
               lambda: conv.add_message(other.user_id, c["conversation_id"], "user", "hi"), lambda: conv.get(user.user_id, "not-a-uuid")):
        with pytest.raises(NotFound):
            fn()
    assert conv.list_for_user(other.user_id) == []
    recent = conv.recent_searches(user.user_id)
    assert recent[0]["filters"] == {"field": "Computer Science", "country": "Germany"}
    assert conv.recent_searches(user.user_id, exclude_conversation=c["conversation_id"]) == []


def test_returning_student_retrieval(user):
    student_service.update_profile(user.student_id, {"gpa": 3.1, "gpa_scale": 4})
    c = conv.create(user.user_id)
    conv.add_message(user.user_id, c["conversation_id"], "user", "hello")
    # simulate a new login: everything comes back from PostgreSQL
    _, token = auth_service.login("profile@example.test", "password-1")
    me = auth_service.resolve_session(token)
    assert student_service.get_profile(me.student_id)["gpa"] == 3.1
    assert conv.list_for_user(me.user_id)[0]["message_count"] == 1
